"""把分镜字段拼装成「可直接投喂给生成平台」的成品提示词。

为什么需要这一层
----------------
模型写的是「镜头内发生什么」，而平台要吃的是「这一镜是什么画面」。两者之间
缺的不是智能，是**固定的结构**：

    85mm 全景，主角在现代室内空间工作，柔和室内光，固定机位，胶片颗粒

景别、焦段、运镜、固定外观锚点都已经在 Shot 的字段里，只是从来没被拼进
`prompt`。把它们交给模型「记得写」，结果就是有的卡片完整、有的只剩一句
「主角保持稳定动作，镜头固定3.5秒」——这正是本模块要消灭的随机性。

设计原则
--------
1. **结构由代码保证，内容由模型提供**：动作、场景、光影由模型写；景别 /
   焦段 / 运镜 / 锚点 / 画质由这里确定性拼装。
2. **锚点不重复**：模型正文里已经出现的 token 不再前置，避免同一条提示词里
   出现两遍 "golden circlet"。
3. **平台适配不是换语言，是换语序与裁剪策略**：即梦/可灵是中文自然语言、
   锚点前置；Runway 是英文逗号短语、锚点内联、上限更紧。
4. **超长先砍可选段，再截断**：优先丢画质词，其次丢光影，绝不动固定外观
   与运镜；实在超了才按标点截断并标记 `truncated`。

平台上限说明
------------
`max_chars` 取的是**保守值**（低于各平台当前实际上限），目的是让卡片里的
提示词在复制到任何平台时都不会被静默截断。数值集中在 `PLATFORM_PROFILES`
里，按实测调整即可，不要散落在调用方。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# --------------------------------------------------------------------------- #
# 平台画像
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class PlatformProfile:
    key: str
    label: str
    #: 成品提示词的主语言：zh 给即梦/可灵，en 给 Runway
    language: str
    #: 单条提示词的保守字符上限（中文按字符数，英文按字符数）
    max_chars: int
    #: 锚点放哪：prefix 前置（中文模型对开头更敏感），inline 内联
    anchor_position: str
    #: 是否支持首帧图生视频；支持时成品提示词会切换成「运动指令」写法
    supports_first_frame: bool
    supports_last_frame: bool = False
    note: str = ""


PLATFORM_PROFILES: dict[str, PlatformProfile] = {
    "jimeng": PlatformProfile(
        key="jimeng",
        label="即梦 Jimeng",
        language="zh",
        max_chars=600,
        anchor_position="prefix",
        supports_first_frame=True,
        note="中文自然语言；图生视频时强调动作与保持首帧，不重复描述场景",
    ),
    "kling": PlatformProfile(
        key="kling",
        label="可灵 Kling",
        language="zh",
        max_chars=800,
        anchor_position="prefix",
        supports_first_frame=True,
        supports_last_frame=True,
        note="中文；支持首尾帧，尾帧场景下要写明「收在什么画面」",
    ),
    "runway": PlatformProfile(
        key="runway",
        label="Runway Gen-3",
        language="en",
        max_chars=900,
        anchor_position="inline",
        supports_first_frame=True,
        note="英文逗号短语；动词优先，景别与运镜用英文术语",
    ),
}

DEFAULT_PLATFORM = "jimeng"

#: 前端模型名 → 平台 key。与 schemas.ModelName 对齐。
MODEL_TO_PLATFORM: dict[str, str] = {
    "即梦 Jimeng": "jimeng",
    "可灵 Kling": "kling",
    "Runway Gen-3": "runway",
}


def profile_for(model_or_platform: str | None) -> PlatformProfile:
    """模型名或平台 key 都能解析；未知值退回默认平台，不让调用方崩。"""
    text = (model_or_platform or "").strip()
    if text in MODEL_TO_PLATFORM:
        text = MODEL_TO_PLATFORM[text]
    if text in PLATFORM_PROFILES:
        return PLATFORM_PROFILES[text]
    lowered = text.lower()
    if lowered in PLATFORM_PROFILES:
        return PLATFORM_PROFILES[lowered]
    return PLATFORM_PROFILES[DEFAULT_PLATFORM]


# --------------------------------------------------------------------------- #
# 中英拆解
# --------------------------------------------------------------------------- #

#: 英文字母开头的一段（含空格、连字符、撇号），用于从「特写 ECU」里分离英文。
_LATIN_TAIL = re.compile(r"[A-Za-z][A-Za-z0-9 '\-]*$")


def split_bilingual(text: str) -> tuple[str, str]:
    """把「特写 ECU」「急速推镜 Crash Zoom」拆成 (中文, 英文)。

    没有英文部分时第二项为空；纯英文时第一项为空。
    项目里的字段约定就是「中文名 + 英文名」，这里只做拆解，不做翻译。
    """
    raw = (text or "").strip()
    if not raw:
        return "", ""
    match = _LATIN_TAIL.search(raw)
    if match is None:
        return raw, ""
    head = raw[: match.start()].strip(" ,，·-—")
    tail = match.group(0).strip(" ,，·-—")
    return head, tail


# --------------------------------------------------------------------------- #
# 风格 → 画质词
# --------------------------------------------------------------------------- #

#: 二创风格对应的画质/影调补充。没有列到的风格用 `GENERAL_GRADE`。
STYLE_GRADE: dict[str, tuple[str, str]] = {
    "搞笑反转": ("明亮高饱和，轻喜剧节奏", "bright saturated palette, lighthearted pacing"),
    "燃向踩点": ("高反差，金色火光，强烈戏剧张力", "high contrast, golden firelight, dramatic tension"),
    "黑深残": ("低饱和，冷调，压抑阴影", "desaturated cool tones, oppressive shadows"),
    "日常整活": ("自然日光，生活质感", "natural daylight, slice-of-life texture"),
}
GENERAL_GRADE = ("电影级光影，浅景深，胶片颗粒", "cinematic lighting, shallow depth of field, film grain")


def grade_for(style: str | None) -> tuple[str, str]:
    return STYLE_GRADE.get((style or "").strip(), GENERAL_GRADE)


# --------------------------------------------------------------------------- #
# 拼装结果
# --------------------------------------------------------------------------- #


@dataclass
class ComposedPrompt:
    zh: str
    en: str
    platform: str
    #: 被长度上限挤掉的段名，便于 UI 提示"为适配平台已省略光影"
    dropped: list[str] = field(default_factory=list)
    truncated: bool = False

    def public(self) -> dict:
        return {
            "platform": self.platform,
            "dropped": list(self.dropped),
            "truncated": self.truncated,
        }


# --------------------------------------------------------------------------- #
# 去重与拼接
# --------------------------------------------------------------------------- #

_PUNCT = " \t\r\n,，.。;；:：、"

#: 时长不该出现在提示词里（模型会把 "3.5 秒" 写进正文，平台不需要）。
_DURATION = re.compile(r"\d+(?:\.\d+)?\s*(?:秒|seconds?|secs?|s\b)", re.IGNORECASE)
#: 正文末尾的运镜从句：已有独立 move 段时要去掉，否则一句里出现两次运镜。
_CAMERA_ZH = re.compile(r"[，,；;]?\s*(?:镜头|相机)[^，。；;,]*$")
_CAMERA_EN = re.compile(r"[,;]?\s*[^,;]*\b(?:camera|shot)\b[^,;]*$", re.IGNORECASE)


#: 英文正文开头的景别从句：前缀已经有 "85mm ECU" 时，再写一遍就是重复。
_EN_SHOT_PREFIX = re.compile(
    r"^(?:an?\s+)?(?:extreme\s+close[- ]?up|close[- ]?up|medium\s+close[- ]?up|"
    r"medium\s+shot|wide\s+shot|full\s+shot|long\s+shot|establishing\s+shot|overhead\s+shot)"
    r"\s*(?:of\s+|,\s*)?",
    re.IGNORECASE,
)


def clean_content(text: str, *, drop_camera_clause: bool) -> str:
    """清掉正文里的时长、重复运镜从句和"首帧"这类元信息词。"""
    cleaned = _DURATION.sub("", text or "")
    if drop_camera_clause:
        cleaned = _CAMERA_ZH.sub("", cleaned)
        cleaned = _CAMERA_EN.sub("", cleaned)
    # "××首帧"是流程用语，不是画面内容，进提示词只会让模型困惑
    cleaned = cleaned.replace("首帧图", "").replace("首帧", "")
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned.strip(" ，,；;。.")


def _norm(text: str) -> str:
    """锚点去重口径：忽略大小写与空白，和 assets_repo.normalize_key 保持一致。"""
    return re.sub(r"\s+", "", text or "").lower()


def missing_anchors(text: str, anchors: list[str] | tuple[str, ...]) -> list[str]:
    """返回还没出现在 text 里的锚点（保序、去重）。"""
    haystack = _norm(text)
    seen: set[str] = set()
    result: list[str] = []
    for token in anchors:
        cleaned = (token or "").strip(" ,，")
        if not cleaned:
            continue
        key = _norm(cleaned)
        if not key or key in seen:
            continue
        seen.add(key)
        if key not in haystack:
            result.append(cleaned)
    return result


def ensure_anchors(text: str, anchors: list[str] | tuple[str, ...]) -> str:
    """把缺失的锚点补到开头（保序、去重、不重复已有）。

    用于「模型已经写好正文，只缺固定外观」的场景（展开 / 微调后的兜底）。
    """
    missing = missing_anchors(text, anchors)
    if not missing:
        return (text or "").strip()
    body = (text or "").strip()
    prefix = ", ".join(missing)
    if not body:
        return prefix
    return f"{prefix}，{body}" if re.search(r"[\u4e00-\u9fff]", body) else f"{prefix}, {body}"


def _trim_to(text: str, limit: int) -> tuple[str, bool]:
    """按标点截断到 limit 以内；截断时补省略号，返回 (文本, 是否截断)。"""
    body = text.strip()
    if len(body) <= limit:
        return body, False
    window = body[: max(0, limit - 1)]
    cut = max(window.rfind(ch) for ch in "。！？.!?；;，,")
    if cut >= limit // 3:
        window = window[:cut]
    return window.rstrip("，,、 ") + "…", True


# --------------------------------------------------------------------------- #
# 中文 / 英文拼装
# --------------------------------------------------------------------------- #


def _compose_zh(
    *,
    size_zh: str,
    lens: str,
    move_zh: str,
    content: str,
    anchors: list[str],
    grade_zh: str,
    has_reference: bool,
    limit: int,
) -> tuple[str, list[str], bool]:
    dropped: list[str] = []
    shot_prefix = " ".join(part for part in (lens, size_zh) if part)
    # 前缀已经写了景别，正文里再来一次"…的全景"就是重复（模型很爱这么写）
    if size_zh and shot_prefix:
        content = content.replace(f"的{size_zh}", "")

    body_parts: list[str] = []
    if content:
        body_parts.append(f"{shot_prefix}：{content}" if shot_prefix else content)
    elif shot_prefix:
        body_parts.append(shot_prefix)

    if has_reference:
        # 图生视频：画质与光影由首帧决定，再写一遍会与首帧打架；
        # 正文里的动作信息仍要保留，所以只去掉画质段。
        body_parts.append("保持首帧中的人物外观、服装与构图不变")
        if move_zh:
            body_parts.append(move_zh)
    else:
        if move_zh:
            body_parts.append(move_zh)
        if grade_zh:
            body_parts.append(grade_zh)

    prefix = ", ".join(missing_anchors("，".join(body_parts), anchors))
    text = "，".join(part for part in [prefix, *body_parts] if part)

    # 超长：先丢画质，再丢运镜（图生视频时运镜比画质重要，反过来丢）
    if len(text) > limit and not has_reference and grade_zh:
        body_parts = [p for p in body_parts if p != grade_zh]
        dropped.append("grade")
        prefix = ", ".join(missing_anchors("，".join(body_parts), anchors))
        text = "，".join(part for part in [prefix, *body_parts] if part)

    if len(text) > limit and move_zh and not has_reference:
        body_parts = [p for p in body_parts if p != move_zh]
        dropped.append("move")
        prefix = ", ".join(missing_anchors("，".join(body_parts), anchors))
        text = "，".join(part for part in [prefix, *body_parts] if part)

    if len(text) > limit:
        text, truncated = _trim_to(text, limit)
        return text, dropped, truncated
    return text, dropped, False


def _compose_en(
    *,
    size_en: str,
    lens: str,
    move_en: str,
    content: str,
    anchors: list[str],
    grade_en: str,
    has_reference: bool,
    limit: int,
) -> tuple[str, list[str], bool]:
    dropped: list[str] = []
    shot_prefix = " ".join(part for part in (lens, size_en) if part)

    body_parts: list[str] = []
    if shot_prefix:
        body_parts.append(shot_prefix)
    if content:
        body_parts.append(content)
    if has_reference:
        body_parts.append("keep the character's look, wardrobe and framing from the first frame")
        if move_en:
            body_parts.append(move_en)
    else:
        if move_en:
            body_parts.append(move_en)
        if grade_en:
            body_parts.append(grade_en)

    prefix = ", ".join(missing_anchors(", ".join(body_parts), anchors))
    text = ", ".join(part for part in [prefix, *body_parts] if part)

    if len(text) > limit and not has_reference and grade_en:
        body_parts = [p for p in body_parts if p != grade_en]
        dropped.append("grade")
        prefix = ", ".join(missing_anchors(", ".join(body_parts), anchors))
        text = ", ".join(part for part in [prefix, *body_parts] if part)

    if len(text) > limit:
        text, truncated = _trim_to(text, limit)
        return text, dropped, truncated
    return text, dropped, False


# --------------------------------------------------------------------------- #
# 对外入口
# --------------------------------------------------------------------------- #


def compose(
    *,
    size: str,
    lens: str,
    move: str,
    content_zh: str = "",
    content_en: str = "",
    anchors: list[str] | tuple[str, ...] = (),
    style: str | None = None,
    has_reference: bool = False,
    platform: str | None = None,
) -> ComposedPrompt:
    """把一镜的元信息 + 正文拼成两版成品提示词。

    参数
    ----
    size / move:   Shot 里的双语字段（"特写 ECU" / "急速推镜 Crash Zoom"）
    content_zh:    模型写的中文正文（动作 + 场景 + 光影）
    content_en:    模型写的英文正文；为空时英文版只保留镜头术语与运镜
    anchors:       固定外观锚点（已按镜头绑定过滤过）
    has_reference: 该镜是否已有参考首帧；True 时切换成图生视频写法
    platform:      平台 key 或前端模型名
    """
    profile = profile_for(platform)
    size_zh, size_en = split_bilingual(size)
    move_zh, move_en = split_bilingual(move)
    grade_zh, grade_en = grade_for(style)
    anchor_list = [item.strip() for item in anchors if (item or "").strip()]

    zh_body = clean_content(content_zh, drop_camera_clause=bool(move_zh))
    en_body = clean_content(content_en, drop_camera_clause=bool(move_en))
    if size_en:
        en_body = _EN_SHOT_PREFIX.sub("", en_body).strip(" ,")
        # 逗号后面接句子时，英文首字母大写会显得断句；只处理常见冠词/代词
        en_body = re.sub(
            r",\s+(The|A|An|He|She|It|They|His|Her)\b",
            lambda m: ", " + m.group(1).lower(),
            en_body,
        )

    zh, dropped_zh, trunc_zh = _compose_zh(
        size_zh=size_zh,
        lens=lens,
        move_zh=move_zh,
        content=zh_body,
        anchors=anchor_list,
        grade_zh=grade_zh,
        has_reference=has_reference,
        limit=profile.max_chars,
    )
    en, dropped_en, trunc_en = _compose_en(
        size_en=size_en,
        lens=lens,
        move_en=move_en,
        content=en_body,
        anchors=anchor_list,
        grade_en=grade_en,
        has_reference=has_reference,
        limit=profile.max_chars,
    )

    dropped = sorted({*dropped_zh, *dropped_en})
    return ComposedPrompt(
        zh=zh, en=en, platform=profile.key, dropped=dropped, truncated=trunc_zh or trunc_en
    )


def compose_for_shot(
    shot,
    *,
    anchors: list[str] | tuple[str, ...] = (),
    style: str | None = None,
    platform: str | None = None,
) -> ComposedPrompt:
    """从已有的 Shot（或 agent 卡片映射出来的 Shot）重新拼装。

    `content_zh` 用 description 兜底：它就是当初被漏掉的那段场景描述。
    """
    has_reference = bool(getattr(shot, "reference_image_id", None))
    return compose(
        size=getattr(shot, "scale", "") or "",
        lens=getattr(shot, "lens", "") or "",
        move=getattr(shot, "move", "") or "",
        content_zh=getattr(shot, "description", "") or "",
        content_en="",
        anchors=anchors,
        style=style,
        has_reference=has_reference,
        platform=platform,
    )


#: 判定一条提示词是不是「半成品」：没有镜头语言（焦段或景别）就算。
_SCALE_WORDS = ("大远景", "远景", "全景", "中景", "近景", "特写", "ELS", "LS", "WS", "MS", "CU", "ECU")
_LENS = re.compile(r"\d{2,3}\s*mm", re.IGNORECASE)


def is_thin(text: str) -> bool:
    """判断提示词是否缺少必要结构。

    只看「有没有镜头语言」：有焦段或景别就是完整文案，只写动作的算半成品。
    不按长度判断——一句很短但带 `85mm 特写` 的提示词是合格的，而
    「主角保持稳定动作，镜头固定3.5秒」虽然不短，却没有任何镜头信息。
    """
    body = (text or "").strip()
    if not body:
        return True
    if _LENS.search(body):
        return False
    lowered = body.lower()
    return not any(word.lower() in lowered for word in _SCALE_WORDS)


def finish_variant(
    text: str,
    *,
    anchors: list[str] | tuple[str, ...] = (),
    platform: str | None = None,
) -> str:
    """收尾一条「平台版」提示词：补固定外观、按该平台上限裁剪。

    平台版来自 a3 适配器，语感更贴平台但最容易漏的就是锚点，所以统一过一遍。
    """
    profile = profile_for(platform)
    body = ensure_anchors(text, anchors)
    body, _ = _trim_to(body, profile.max_chars)
    return body


def apply(
    shot,
    *,
    anchors: list[str] | tuple[str, ...] = (),
    style: str | None = None,
    platform: str | None = None,
):
    """把一条已存在的 Shot 收敛成成品提示词，返回新对象（不改原对象）。

    两种情况：
    - 半成品（历史项目 / 旧计划里存下来的）：用 description 重新拼装；
    - 已经是完整文案（模型展开或用户手改）：只补缺失锚点，不动正文。
    """
    anchor_list = [item for item in anchors if (item or "").strip()]
    if is_thin(getattr(shot, "prompt", "")):
        composed = compose_for_shot(shot, anchors=anchor_list, style=style, platform=platform)
        zh = composed.zh
        # 英文侧如果原本就更完整（模型写过完整英文），保留原文只补锚点
        en = (
            composed.en
            if is_thin(getattr(shot, "runwayPrompt", ""))
            else ensure_anchors(getattr(shot, "runwayPrompt", ""), anchor_list)
        )
    else:
        zh = ensure_anchors(getattr(shot, "prompt", ""), anchor_list)
        en = ensure_anchors(getattr(shot, "runwayPrompt", ""), anchor_list)
    return shot.model_copy(update={"prompt": zh, "runwayPrompt": en})
