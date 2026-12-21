"""分镜体检：不调模型，只用确定性规则把「这条片子大概率会崩在哪」指出来。

这层的价值和 PenShot 里的画质评分一样：**让它可解释、可复现、可回归**。
分数不重要，重要的是每条问题都带三样东西——

``shot_id``  定位到第几个镜头，不让人对着 8 条提示词肉眼找；
``hint``     怎么改，一句话讲清依据；
``fix``      谁来改：``auto`` 能确定性修，``llm`` 要重写，``none`` 需要人拍板。

分数规则刻意做得粗暴：error 扣 15，warning 扣 5，info 扣 1。
任何一条 error 都会让 ``blocked`` 为真——这意味着「不要直接拿这条片子去生成」，
而不是「这个分镜不合格」。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable, Sequence

import prompt_lint

#: 严重度排序用（小的更严重），前端按这个顺序展示。
SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}
SEVERITY_LABELS = {"error": "必须处理", "warning": "建议处理", "info": "可选"}
FIX_LABELS = {"auto": "可自动修复", "llm": "需重写", "none": "需人工判断"}

#: 单镜时长的合理窗口。schemas 里的 ``_duration`` 会把越界值夹到 3–6 秒，
#: 这里把这个窗口当成硬约束来查，越界即 error。
DURATION_MIN = 3
DURATION_MAX = 6

#: 全片时长的合理窗口（短剧演示片量级）。
TOTAL_MIN = 12
TOTAL_MAX = 45

#: 至少这么多个镜头才要求有建立镜头（少镜时每个都在交代信息，不必强求）。
ESTABLISHING_MIN_SHOTS = 4

WIDE_SCALES = ("大远景", "远景", "全景")
CLOSE_SCALES = ("近景", "特写", "大特写")

#: 连续同景别/同运镜到这个长度就算单调。
MONOTONY_RUN = 3


@dataclass(frozen=True)
class Issue:
    code: str
    severity: str
    message: str
    hint: str
    fix: str
    shot_id: int | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "hint": self.hint,
            "fix": self.fix,
            "shot_id": self.shot_id,
            "severity_label": SEVERITY_LABELS.get(self.severity, self.severity),
            "fix_label": FIX_LABELS.get(self.fix, self.fix),
        }


@dataclass(frozen=True)
class Rule:
    code: str
    title: str
    severity: str
    fix: str
    description: str

    def to_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "title": self.title,
            "severity": self.severity,
            "severity_label": SEVERITY_LABELS.get(self.severity, self.severity),
            "fix": self.fix,
            "fix_label": FIX_LABELS.get(self.fix, self.fix),
            "description": self.description,
        }


#: 规则清单，``GET /api/v1/storyboard/rules`` 原样返回给前端做说明。
RULES: tuple[Rule, ...] = (
    Rule(
        "SHOT_COUNT_LOW",
        "镜头太少",
        "warning",
        "none",
        "少于 3 个镜头的片子基本只是一张会动的图，撑不起一次反转。",
    ),
    Rule(
        "DURATION_RANGE",
        "单镜时长越界",
        "error",
        "auto",
        f"单镜时长必须在 {DURATION_MIN}–{DURATION_MAX} 秒之间，越界会被平台截断或拒绝。",
    ),
    Rule(
        "TOTAL_DURATION",
        "全片时长跑偏",
        "warning",
        "none",
        f"全片时长落在 {TOTAL_MIN}–{TOTAL_MAX} 秒之外时，节奏会明显过快或拖沓。",
    ),
    Rule(
        "ESTABLISHING_MISSING",
        "缺少建立镜头",
        "warning",
        "llm",
        "4 镜以上却没有一个远/全景，观众不知道人物站在哪儿就进入近景了。",
    ),
    Rule(
        "SCALE_MONOTONY",
        "景别连续重复",
        "warning",
        "llm",
        f"连续 {MONOTONY_RUN} 个镜头用同一景别，剪辑台上会显得在重复。",
    ),
    Rule(
        "MOVE_MONOTONY",
        "运镜连续重复",
        "warning",
        "llm",
        f"连续 {MONOTONY_RUN} 个镜头用同一运镜，画面会失去呼吸。",
    ),
    Rule(
        "DUPLICATE_PROMPT",
        "提示词重复",
        "warning",
        "llm",
        "两个镜头正文几乎一样，生成出来会是同一条素材。",
    ),
    Rule(
        "PROMPT_EMPTY",
        "提示词为空",
        "error",
        "llm",
        "没有任何内容的提示词不可能生成出想要的画面。",
    ),
    Rule(
        "SEGMENT_SHOT",
        "缺少镜头语言",
        "warning",
        "auto",
        "提示词里没有焦段或景别，模型会自己决定画幅，与其他镜头对不齐。",
    ),
    Rule(
        "SEGMENT_ANCHORS",
        "缺少人设锚点",
        "error",
        "auto",
        "人设锚点没进提示词，同一角色在下一镜就会变成另一个人。",
    ),
    Rule(
        "SEGMENT_CONTENT",
        "画面正文过薄",
        "warning",
        "llm",
        "去掉镜头语言和人设后剩下的内容太少，模型没有可执行的画面信息。",
    ),
    Rule(
        "SEGMENT_MOVE",
        "运镜没进提示词",
        "warning",
        "auto",
        "卡片选了运镜但提示词里没有，生成时运镜会丢失。",
    ),
    Rule(
        "SEGMENT_GRADE",
        "缺少画质词",
        "info",
        "auto",
        "没有画质/胶片类收尾词，出片会更平。",
    ),
    Rule(
        "SEGMENT_LENGTH",
        "超出平台字数",
        "error",
        "auto",
        "超过平台上限的部分会被截断，结尾的画质词和人设锚点会先丢。",
    ),
    Rule(
        "CHARACTER_OVERLOAD",
        "同框角色过多",
        "warning",
        "none",
        "一镜里超过 3 个绑定角色时，多人物一致性和穿模风险会陡增。",
    ),
    Rule(
        "NEGATIVE_MISSING",
        "缺少负向提示词",
        "info",
        "auto",
        "没有负向词就少了「避免换脸/多指/字幕」这层护栏。",
    ),
    Rule(
        "REFERENCE_MISSING",
        "缺少首帧参考",
        "info",
        "none",
        "全片没有一张参考图，角色一致性只能靠文字锚点，跨镜漂移风险高。",
    ),
)

_RULES_BY_CODE = {rule.code: rule for rule in RULES}

MAX_CHARACTERS_PER_SHOT = 3


@dataclass
class AuditReport:
    issues: list[Issue] = field(default_factory=list)
    score: int = 100

    @property
    def blocked(self) -> bool:
        return any(issue.severity == "error" for issue in self.issues)

    def count(self, severity: str) -> int:
        return sum(1 for issue in self.issues if issue.severity == severity)

    def codes(self) -> set[str]:
        return {issue.code for issue in self.issues}

    def to_dict(self) -> dict[str, object]:
        ordered = sorted(
            self.issues,
            key=lambda issue: (SEVERITY_ORDER.get(issue.severity, 9), issue.shot_id or 0, issue.code),
        )
        return {
            "issues": [issue.to_dict() for issue in ordered],
            "score": self.score,
            "blocked": self.blocked,
            "errors": self.count("error"),
            "warnings": self.count("warning"),
            "infos": self.count("info"),
        }


def _add(report: AuditReport, code: str, message: str, *, shot_id: int | None = None, hint: str | None = None) -> None:
    """按规则表登记一条问题，消息里只补变量部分，避免每条都手写严重度。"""

    rule = _RULES_BY_CODE[code]
    report.issues.append(
        Issue(
            code=code,
            severity=rule.severity,
            message=message,
            hint=hint or rule.description,
            fix=rule.fix,
            shot_id=shot_id,
        )
    )


def _seconds(duration: str) -> int:
    digits = "".join(ch for ch in str(duration or "") if ch.isdigit())
    return int(digits) if digits else 0


def _runs(values: Sequence[str], length: int) -> list[int]:
    """返回每一段「连续相同值」的起始下标，长度达到 ``length`` 才算。"""

    starts: list[int] = []
    index = 0
    while index < len(values):
        end = index + 1
        while end < len(values) and values[end] == values[index]:
            end += 1
        if end - index >= length:
            starts.append(index)
        index = end
    return starts


def _check_plan_shape(shots: Sequence) -> list[Issue]:
    """镜数 / 时长 / 景别 / 运镜这类「编排层」问题，与提示词内容无关。"""

    issues: list[Issue] = []
    report = AuditReport()
    total = len(shots)

    if total and total < 3:
        _add(report, "SHOT_COUNT_LOW", f"全片只有 {total} 个镜头")

    seconds = 0
    for shot in shots:
        length = _seconds(getattr(shot, "duration", ""))
        seconds += length
        if length and not (DURATION_MIN <= length <= DURATION_MAX):
            _add(
                report,
                "DURATION_RANGE",
                f"第 {shot.id} 镜时长 {length} 秒",
                shot_id=shot.id,
            )

    if total >= 2 and not (TOTAL_MIN <= seconds <= TOTAL_MAX):
        _add(report, "TOTAL_DURATION", f"全片 {seconds} 秒")

    scales = [str(getattr(shot, "scale", "")) for shot in shots]
    moves = [str(getattr(shot, "move", "")) for shot in shots]

    # scale 是「中文 缩写」双写（如「全景 WS」），必须按子串判断，不能整串相等。
    has_wide = any(any(wide in scale for wide in WIDE_SCALES) for scale in scales)
    if total >= ESTABLISHING_MIN_SHOTS and not has_wide:
        _add(
            report,
            "ESTABLISHING_MISSING",
            f"{total} 个镜头里没有全景或远景",
            hint="把任意一镜改成全景作为开场建立，或在第二镜补一个环境远景。",
        )

    for start in _runs(scales, MONOTONY_RUN):
        _add(
            report,
            "SCALE_MONOTONY",
            f"第 {shots[start].id}–{shots[start + MONOTONY_RUN - 1].id} 镜都是「{scales[start]}」",
            shot_id=shots[start].id,
        )

    for start in _runs(moves, MONOTONY_RUN):
        _add(
            report,
            "MOVE_MONOTONY",
            f"第 {shots[start].id}–{shots[start + MONOTONY_RUN - 1].id} 镜都是「{moves[start]}」",
            shot_id=shots[start].id,
        )

    issues.extend(report.issues)
    return issues


def _check_prompts(
    shots: Sequence,
    *,
    anchors: Sequence[str],
    anchors_for: Callable[[object], Sequence[str]] | None,
    platform: str | None,
) -> list[Issue]:
    """提示词契约问题：直接复用 ``prompt_lint``，保证与前端标签一致。"""

    report = AuditReport()
    seen: dict[str, int] = {}

    for shot in shots:
        prompt = str(getattr(shot, "prompt", "") or "").strip()
        if not prompt:
            _add(report, "PROMPT_EMPTY", f"第 {shot.id} 镜提示词为空", shot_id=shot.id)
            continue

        # 正文重复检测：只比较去掉空白后的正文，长度差太远的直接跳过。
        key = "".join(prompt.split()).lower()
        if len(key) >= 20 and key in seen:
            _add(
                report,
                "DUPLICATE_PROMPT",
                f"第 {shot.id} 镜与第 {seen[key]} 镜正文重复",
                shot_id=shot.id,
                hint="两镜要么换机位/动作，要么合并成一镜，否则剪出来是同一段素材。",
            )
        else:
            seen.setdefault(key, shot.id)

        character_ids = list(getattr(shot, "character_ids", None) or [])
        if len(character_ids) > MAX_CHARACTERS_PER_SHOT:
            _add(
                report,
                "CHARACTER_OVERLOAD",
                f"第 {shot.id} 镜绑定了 {len(character_ids)} 个角色",
                shot_id=shot.id,
            )

        if not str(getattr(shot, "negativePrompt", "") or "").strip():
            _add(report, "NEGATIVE_MISSING", f"第 {shot.id} 镜没有负向提示词", shot_id=shot.id)

        try:
            shot_anchors = anchors_for(shot) if anchors_for else anchors
            result = prompt_lint.lint_shot(shot, anchors=shot_anchors, platform=platform)
        except Exception:  # noqa: BLE001 - 体检宁可缺一条，也不能让整个请求 500
            continue

        for segment in result.get("missing", []):
            code = f"SEGMENT_{segment.upper()}"
            if code not in _RULES_BY_CODE:
                continue
            detail = {
                "shot": "缺少焦段与景别",
                "anchors": "缺少人设锚点",
                "content": "正文信息不足",
                "move": "运镜没写进提示词",
                "grade": "缺少画质词",
                "length": f"超出平台上限（{result.get('chars')}/{result.get('limit')}）",
            }.get(segment, segment)
            _add(report, code, f"第 {shot.id} 镜{detail}", shot_id=shot.id)

    return report.issues


def audit_shots(
    shots: Sequence,
    *,
    anchors: Sequence[str] = (),
    anchors_for: Callable[[object], Sequence[str]] | None = None,
    platform: str | None = None,
) -> AuditReport:
    """体检一组已经写好提示词的镜头。

    锚点必须按镜头解析：``anchors_for(shot)`` 传入时会逐镜取该镜绑定角色的锚点，
    否则拿全项目的锚点去查「缺锚点」，没出场的角色会被误报成缺失。
    """

    report = AuditReport()
    report.issues.extend(_check_plan_shape(shots))
    report.issues.extend(_check_prompts(shots, anchors=anchors, anchors_for=anchors_for, platform=platform))

    if len(shots) >= 2 and not any(getattr(shot, "reference_image_id", None) for shot in shots):
        _add(report, "REFERENCE_MISSING", "全片没有首帧参考图")

    penalty = {"error": 15, "warning": 5, "info": 1}
    total = sum(penalty.get(issue.severity, 0) for issue in report.issues)
    report.score = max(0, 100 - total)
    return report


def audit_plan(plan, *, platform: str | None = None) -> AuditReport:
    """体检一份「还没展开成提示词」的分镜计划（编排层规则 + 镜内角色数）。"""

    shots = list(getattr(plan, "shots", []) or [])
    report = AuditReport()
    report.issues.extend(_check_plan_shape(shots))

    for shot in shots:
        character_ids = list(getattr(shot, "character_ids", None) or [])
        if len(character_ids) > MAX_CHARACTERS_PER_SHOT:
            _add(
                report,
                "CHARACTER_OVERLOAD",
                f"第 {shot.id} 镜绑定了 {len(character_ids)} 个角色",
                shot_id=shot.id,
            )

    penalty = {"error": 15, "warning": 5, "info": 1}
    report.score = max(0, 100 - sum(penalty.get(issue.severity, 0) for issue in report.issues))
    return report


def rule_index() -> list[dict[str, str]]:
    return [rule.to_dict() for rule in RULES]


def fixable(issues: Iterable[Issue], *, strategy: str = "auto") -> list[Issue]:
    """挑出指定修复策略能处理的问题（发给 repair 用）。"""

    return [issue for issue in issues if issue.fix == strategy]
