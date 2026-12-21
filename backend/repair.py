"""分镜修复：先确定性地补，再把补不动的交给定向重写。

顺序是刻意的——

1. **确定性补齐**（零成本、可回归）：时长夹回窗口、补人设锚点、补运镜、补画质词、
   裁到平台上限、补负向词。这些没有创作判断，交给模型只会引入漂移。
2. **定向重写**（花 token、有风险）：只有「正文太薄」「与别镜重复」「景别/运镜连续重复」
   这类需要重新想内容的才调模型，并且每轮每镜最多改一次。

三个硬约束，防止修复循环变成吞钱黑洞：

- 每轮最多改 ``MAX_SHOTS_PER_ROUND`` 个镜头，最多 ``payload.rounds`` 轮；
- 每轮结束重新体检，问题数没下降就立刻停（``no_progress``），不做无意义重试；
- 没配模型密钥时退化成 ``auto_only`` 并把原因写进 ``note``，不抛 500。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import anchor_kit
import audit
import negative_prompt
import prompt_builder
import prompt_lint
import storyboard
from errors import MissingConfigError, UpstreamError
from schemas import RepairRequest, Shot

logger = logging.getLogger(__name__)

#: 每轮最多让模型重写几镜，控制单次修复的成本上限。
MAX_SHOTS_PER_ROUND = 4

#: 需要重写正文的问题 → 给模型的一句指令。
FIX_INSTRUCTIONS: dict[str, str] = {
    "SEGMENT_CONTENT": "画面正文信息太少：补足主体动作、环境细节与情绪，但不要删掉已有的人设锚点。",
    "SEGMENT_ANCHORS": "缺人设锚点：把角色固定外观写进提示词开头。",
    "DUPLICATE_PROMPT": "这一镜与另一镜正文重复：换机位或换动作，让画面信息独立。",
    "PROMPT_EMPTY": "提示词为空：按这一镜的景别、运镜与绑定角色重写完整提示词。",
    "ESTABLISHING_MISSING": "全片缺少建立镜头：把这一镜改成能交代空间关系的全景或远景。",
    "SCALE_MONOTONY": "景别与相邻镜重复：换一个明显不同的景别。",
    "MOVE_MONOTONY": "运镜与相邻镜重复：换一种运镜，避免画面节奏重复。",
}


@dataclass
class RepairOutcome:
    shots: list[Shot]
    before: dict[str, object]
    after: dict[str, object]
    rounds: int = 0
    llm_calls: int = 0
    mode: str = "auto_only"
    applied: list[dict[str, object]] = field(default_factory=list)
    note: str = ""

    def to_payload(self) -> dict[str, object]:
        return {
            "shots": self.shots,
            "before": self.before,
            "after": self.after,
            "rounds": self.rounds,
            "llm_calls": self.llm_calls,
            "mode": self.mode,
            "applied": self.applied,
            "note": self.note,
        }


def _seconds(duration: str) -> int:
    digits = "".join(ch for ch in str(duration or "") if ch.isdigit())
    return int(digits) if digits else 0


def _contains(text: str, term: str) -> bool:
    return prompt_builder._norm(term) in prompt_builder._norm(text)


def _append(text: str, term: str, language: str) -> str:
    """把缺的词补在结尾；已经有就原样返回。"""

    term = term.strip(" ，,")
    if not term or _contains(text, term):
        return text
    separator = "，" if language == "zh" else ", "
    return f"{text.rstrip('，,。 ')}{separator}{term}"


def _patch(shot: Shot, *, prompt: str | None = None, runway: str | None = None, **fields) -> Shot:
    update: dict[str, object] = dict(fields)
    if prompt is not None and prompt != shot.prompt:
        update["prompt"] = prompt
    if runway is not None and shot.runwayPrompt and runway != shot.runwayPrompt:
        update["runwayPrompt"] = runway
    return shot.model_copy(update=update) if update else shot


def _clamp_duration(shot: Shot) -> tuple[Shot, bool]:
    seconds = _seconds(shot.duration)
    clamped = min(audit.DURATION_MAX, max(audit.DURATION_MIN, seconds or 4))
    if clamped == seconds:
        return shot, False
    return shot.model_copy(update={"duration": f"{clamped:02d}s"}), True


def _auto_shot(
    shot: Shot,
    *,
    anchors: tuple[str, ...],
    style: str | None,
    platform: str,
) -> tuple[Shot, list[str]]:
    """确定性地把这一镜能补的都补上，返回（新镜头, 做过的动作码）。"""

    actions: list[str] = []
    shot, clamped = _clamp_duration(shot)
    if clamped:
        actions.append("DURATION_CLAMPED")

    profile = prompt_builder.profile_for(platform)
    grade_zh, grade_en = prompt_builder.grade_for(style or "")

    prompt = shot.prompt
    runway = shot.runwayPrompt

    # 正文薄到没有可执行信息时，直接按景别/运镜/角色重拼一份，比在残句上打补丁可靠。
    if prompt_builder.is_thin(prompt):
        shot = prompt_builder.apply(shot, anchors=anchors, style=style, platform=platform)
        actions.append("REBUILT")
        prompt, runway = shot.prompt, shot.runwayPrompt
    else:
        if anchors and prompt_builder.missing_anchors(prompt, anchors):
            prompt = prompt_builder.ensure_anchors(prompt, anchors)
            actions.append("ANCHORS_ADDED")

        move_zh, move_en = prompt_builder.split_bilingual(shot.move)
        if move_zh and not _contains(prompt, move_zh):
            prompt = _append(prompt, move_zh, "zh")
            actions.append("MOVE_ADDED")
        if runway and move_en and not _contains(runway, move_en):
            runway = _append(runway, move_en, "en")

        if not prompt_lint._has_grade(prompt):
            prompt = _append(prompt, grade_zh, "zh")
            actions.append("GRADE_ADDED")
        if runway and not prompt_lint._has_grade(runway):
            runway = _append(runway, grade_en, "en")

    trimmed_zh, cut_zh = prompt_builder._trim_to(prompt, profile.max_chars)
    if cut_zh:
        prompt = trimmed_zh
        actions.append("TRIMMED")

    shot = _patch(shot, prompt=prompt, runway=runway)

    if not str(shot.negativePrompt or "").strip():
        shot = negative_prompt.attach(shot, has_characters=bool(shot.character_ids), platform=platform)
        actions.append("NEGATIVE_ADDED")

    return shot, actions


def _tokens_for(payload: RepairRequest, shot: Shot) -> tuple[str, ...]:
    """按这一镜绑定的角色取锚点，与 /lint、/shot 的口径保持一致。

    必须逐镜解析：把全项目锚点一次性注入，会让没出场的角色词也写进这一镜。
    """

    try:
        return tuple(
            anchor_kit.anchor_tokens(
                anchor_kit.resolve(payload.character_anchors, payload.anchors, shot.character_ids)
            )
        )
    except Exception:  # noqa: BLE001 - 锚点解析失败不该让修复整体失败
        logger.exception("repair: 第 %s 镜锚点解析失败，退化为空锚点", getattr(shot, "id", "?"))
        return ()


def _llm_targets(report: audit.AuditReport, shots: list[Shot]) -> list[tuple[Shot, str]]:
    """挑出需要模型重写的镜头，每镜合成一句指令。"""

    instructions: dict[int, list[str]] = {}
    for issue in report.issues:
        if issue.fix != "llm":
            continue
        target_id = issue.shot_id or (shots[0].id if shots else 0)
        text = FIX_INSTRUCTIONS.get(issue.code)
        if not text:
            continue
        bucket = instructions.setdefault(target_id, [])
        if text not in bucket:
            bucket.append(text)

    by_id = {shot.id: shot for shot in shots}
    ordered = [by_id[shot_id] for shot_id in sorted(instructions) if shot_id in by_id]
    return [(shot, "；".join(instructions[shot.id])) for shot in ordered[:MAX_SHOTS_PER_ROUND]]


async def repair(
    payload: RepairRequest,
    *,
    client=None,
) -> RepairOutcome:
    """跑一遍修复流程。``strategy`` 决定停在哪一步：auto / llm / both。"""

    platform = prompt_builder.profile_for(payload.model).key
    anchors_for = lambda shot: _tokens_for(payload, shot)  # noqa: E731 - 只是个闭包

    shots = list(payload.shots)
    before = audit.audit_shots(shots, anchors_for=anchors_for, platform=platform)
    before_dict = before.to_dict()

    applied: list[dict[str, object]] = []
    outcome = RepairOutcome(shots=shots, before=before_dict, after=before_dict)

    if payload.strategy in {"auto", "both"}:
        repaired: list[Shot] = []
        for shot in shots:
            updated, actions = _auto_shot(
                shot, anchors=anchors_for(shot), style=payload.style, platform=platform
            )
            repaired.append(updated)
            applied.append({"shot_id": shot.id, "actions": actions})
        shots = repaired
        outcome.shots = shots

    report = audit.audit_shots(shots, anchors_for=anchors_for, platform=platform)

    if payload.strategy in {"llm", "both"}:
        outcome.mode = "mixed" if payload.strategy == "both" else "llm"
        for round_index in range(payload.rounds):
            targets = _llm_targets(report, shots)
            if not targets:
                break
            changed = False
            for shot, instruction in targets:
                try:
                    rewritten = await storyboard.refine_shot(
                        _refine_payload(payload, shot=shot, instruction=instruction),
                        client=client,
                    )
                except MissingConfigError:
                    outcome.note = "未配置模型密钥，只完成了确定性修复（auto）。"
                    outcome.mode = "auto_only"
                    report = audit.audit_shots(shots, anchors_for=anchors_for, platform=platform)
                    outcome.after = report.to_dict()
                    outcome.applied = applied
                    return outcome
                except (UpstreamError, ValueError) as exc:
                    # 单镜失败不影响其它镜，记一笔继续。
                    logger.warning("repair: 第 %s 镜重写失败：%s", shot.id, exc)
                    applied.append({"shot_id": shot.id, "actions": ["LLM_FAILED"]})
                    continue
                rewritten = _keep_bindings(shot, rewritten)
                shots = [rewritten if item.id == shot.id else item for item in shots]
                applied.append({"shot_id": shot.id, "actions": ["LLM_REWRITTEN"]})
                changed = True

            outcome.rounds += 1
            if not changed:
                break

            updated_report = audit.audit_shots(shots, anchors_for=anchors_for, platform=platform)
            if len(updated_report.issues) >= len(report.issues):
                # 改完问题数没下降：说明模型没抓到点，继续只会烧钱。
                report = updated_report
                outcome.note = outcome.note or "第 %d 轮修复后问题数没有下降，已停止重写。" % (round_index + 1)
                break
            report = updated_report

    outcome.shots = shots
    outcome.after = report.to_dict()
    outcome.applied = applied
    outcome.llm_calls = sum(1 for item in applied if "LLM_REWRITTEN" in item["actions"])
    # 一次重写都没发生（比如本来就挑不出该重写的镜），模式要如实反映。
    if outcome.llm_calls == 0 and outcome.mode != "auto_only":
        outcome.mode = "auto_only"
    return outcome


def _refine_payload(payload: RepairRequest, *, shot: Shot, instruction: str):
    """用修复指令拼一份 RefineRequest，复用现成的单镜改写通道。"""

    from schemas import RefineRequest

    return RefineRequest(
        shot=shot,
        instruction=instruction,
        model=payload.model,
        anchors=payload.anchors,
        character_anchors=payload.character_anchors,
    )


def _keep_bindings(original: Shot, rewritten: Shot) -> Shot:
    """模型总会漏字段：绑定关系、负向词、首帧参考必须以原镜头为准。"""

    update: dict[str, object] = {"id": original.id}
    if not rewritten.character_ids:
        update["character_ids"] = original.character_ids
    if rewritten.reference_image_id is None:
        update["reference_image_id"] = original.reference_image_id
    if not str(rewritten.negativePrompt or "").strip():
        update["negativePrompt"] = original.negativePrompt
    if not rewritten.platform_prompts:
        update["platform_prompts"] = original.platform_prompts
    return rewritten.model_copy(update=update)
