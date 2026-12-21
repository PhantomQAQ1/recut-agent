"""前后端共享的数据契约。

字段名、取值必须与 frontend/src/App.vue 的 Shot 类型逐一对齐，否则前端渲染会错位。
模型输出一律先经过 normalize_shot 收敛，再进入 Shot 校验——不能直接信任模型。
"""

from __future__ import annotations

import re
from typing import Literal, get_args

from pydantic import BaseModel, Field, ValidationError

# 调色板 id 沿用 Tailwind 风格的字符串（历史数据不变），
# 但前端渲染不再依赖 Tailwind 类名——.scene-art 原来用的是写死的渐变，
# 类名从未生效。现在由 frontend/src/lib/palettes.ts 把 id 映射成具体色值。
Palette = Literal[
    "from-amber-950 via-orange-950 to-slate-950",
    "from-indigo-950 via-slate-900 to-amber-950",
    "from-red-950 via-amber-950 to-slate-950",
    "from-teal-950 via-emerald-950 to-slate-950",
    "from-violet-950 via-purple-950 to-slate-950",
    "from-stone-800 via-stone-950 to-slate-950",
    "from-sky-950 via-slate-900 to-indigo-950",
    "from-rose-950 via-red-950 to-stone-950",
]
Scene = Literal["lantern", "curtain", "sparks"]

PALETTES: tuple[str, ...] = get_args(Palette)
SCENES: tuple[str, ...] = get_args(Scene)

SCALES: tuple[str, ...] = (
    "大远景 ELS",
    "远景 LS",
    "全景 WS",
    "中景 MS",
    "近景 CU",
    "特写 ECU",
)
LENSES: tuple[int, ...] = (24, 28, 35, 50, 85)
MAX_SHOTS = 8


class Shot(BaseModel):
    id: int
    duration: str = Field(pattern=r"^\d{2}s$", description="形如 04s，取值 3-6 秒")
    scale: str
    lens: str
    move: str
    title: str = Field(min_length=1, max_length=80)
    description: str
    prompt: str
    runwayPrompt: str
    edit: str = ""
    palette: Palette
    scene: Scene
    # C1：参考首帧（uploads.id）。旧数据没有该字段，必须可选。
    reference_image_id: int | None = None
    # F1：本镜绑定的角色资产 id（存在 storyboard JSON 里，不需要单独建表）。
    # 模型若返回同名字段，会被 normalize_shot 丢弃，不能让模型改写绑定。
    character_ids: list[int] | None = None
    # G2：三家平台版提示词（jimeng / kling / runway），由 a3 适配器产出。
    # 只作为「按需取用」的副本，标准版 prompt / runwayPrompt 仍是唯一事实来源。
    platform_prompts: dict[str, str] = Field(default_factory=dict)
    # G2：生成平台版时用的是哪一版标准提示词，用来判断是否已过期。
    platform_source: str = ""
    # H1：负向提示词。由 negative_prompt 按镜头事实确定性拼装，不接受模型自由发挥，
    # 所以 normalize_shot 不会从模型输出里读这个字段。
    negativePrompt: str = ""


ModelName = Literal["即梦 Jimeng", "可灵 Kling", "Runway Gen-3"]


class CharacterAnchorIn(BaseModel):
    """G1：前端传来的结构化人物锚点（由后端 anchor_kit 编译后下发，再原样回传）。

    与 `anchor_kit.CharacterAnchor` 对齐。保留旧的 `anchors: list[str]`
    作兼容输入：老项目和外部调用方只有扁平 token，仍要能正常生成。
    """

    character_id: int = 0
    name: str = ""
    immutable: list[str] = Field(default_factory=list, max_length=12)
    identity: list[str] = Field(default_factory=list, max_length=6)
    mutable: list[str] = Field(default_factory=list, max_length=8)


class GenerateRequest(BaseModel):
    idea: str = Field(min_length=1, description="Story premise or creative idea")
    style: str = Field(default="燃向踩点")
    anchors: list[str] = Field(default_factory=list, max_length=12)
    # 结构化锚点优先；为空时回退到 anchors 的扁平注入。
    character_anchors: list[CharacterAnchorIn] = Field(default_factory=list, max_length=8)
    model: ModelName = "即梦 Jimeng"


class GenerateResponse(BaseModel):
    status: Literal["ok"] = "ok"
    source: Literal["llm", "demo"] = "llm"
    shots: list[Shot]
    warning: str | None = None


# --------------------------------------------------------------------------- #
# B4：两阶段生成（先计划，再逐镜展开）
# --------------------------------------------------------------------------- #


class OriginalPlanFields(BaseModel):
    duration: str
    scale: str
    lens: str
    move: str
    purpose: str = ""


class PlannedShot(BaseModel):
    index: int
    duration: str = Field(pattern=r"^\d{2}s$")
    scale: str
    lens: str
    move: str
    purpose: str = ""
    agent_shot: Shot | None = None
    original_plan: OriginalPlanFields | None = None


class ShotPlan(BaseModel):
    total_seconds: int
    narrative: str = ""
    shots: list[PlannedShot] = Field(min_length=1, max_length=MAX_SHOTS)


class AuditIssueOut(BaseModel):
    """体检问题。字段与 backend/audit.py 的 Issue.to_dict() 对齐。"""

    code: str
    severity: Literal["error", "warning", "info"]
    severity_label: str = ""
    message: str
    hint: str = ""
    fix: Literal["auto", "llm", "none"] = "none"
    fix_label: str = ""
    shot_id: int | None = None


class QualitySummary(BaseModel):
    """计划阶段的体检摘要：只给结论和条数，完整问题走 /audit。"""

    score: int = 100
    blocked: bool = False
    errors: int = 0
    warnings: int = 0
    infos: int = 0
    issues: list[AuditIssueOut] = Field(default_factory=list)


class PlanResponse(BaseModel):
    status: Literal["ok"] = "ok"
    plan: ShotPlan
    # H2：计划一生成就能看到「哪几镜有问题」，不用等展开完再体检。
    quality: QualitySummary | None = None


# --------------------------------------------------------------------------- #
# G2：三家平台版提示词的后台补齐
# --------------------------------------------------------------------------- #


class PlatformFillRequest(BaseModel):
    """把已经拼好的标准提示词交给适配器，批量生成其它平台版。

    前端在拿到计划后异步调用，失败不影响主流程，所以这里不做重试。
    """

    shots: list[Shot] = Field(min_length=1, max_length=MAX_SHOTS)
    platforms: list[str] = Field(default_factory=list, max_length=3)
    style: str = ""
    anchors: list[str] = Field(default_factory=list, max_length=12)
    character_anchors: list[CharacterAnchorIn] = Field(default_factory=list, max_length=8)


class PlatformVariant(BaseModel):
    shot_id: int
    platform_prompts: dict[str, str] = Field(default_factory=dict)
    #: 这批平台版是基于哪一版标准提示词生成的，用于前端判断能否合并到某张卡片
    source: str = ""


class PlatformFillResponse(BaseModel):
    status: Literal["ok"] = "ok"
    variants: list[PlatformVariant] = Field(default_factory=list)
    warning: str | None = None


# --------------------------------------------------------------------------- #
# G3：提示词结构体检（缺哪一段）
# --------------------------------------------------------------------------- #


class LintRequest(BaseModel):
    shots: list[Shot] = Field(min_length=1, max_length=MAX_SHOTS)
    anchors: list[str] = Field(default_factory=list, max_length=12)
    character_anchors: list[CharacterAnchorIn] = Field(default_factory=list, max_length=8)
    platform: ModelName = "即梦 Jimeng"


class LintShotResult(BaseModel):
    shot_id: int
    missing: list[str] = Field(default_factory=list)
    chars: int = 0
    limit: int = 0
    over_limit: bool = False


class LintSummary(BaseModel):
    total: int = 0
    missing_any: int = 0
    over_limit: int = 0


class LintResponse(BaseModel):
    status: Literal["ok"] = "ok"
    shots: list[LintShotResult] = Field(default_factory=list)
    summary: LintSummary = Field(default_factory=LintSummary)
    #: 段名 → 中文名；前端直接用它渲染，避免两端各维护一份
    labels: dict[str, str] = Field(default_factory=dict)


class ExpandShotRequest(BaseModel):
    idea: str = Field(min_length=1)
    style: str = "燃向踩点"
    anchors: list[str] = Field(default_factory=list, max_length=12)
    character_anchors: list[CharacterAnchorIn] = Field(default_factory=list, max_length=8)
    # 本镜绑定的角色 id：据此做镜头级过滤，只注入这一镜真正出场的角色。
    # 缺失为旧项目继承；显式空列表表示不绑定人物。
    character_ids: list[int] | None = Field(default=None, max_length=8)
    model: ModelName = "即梦 Jimeng"
    plan: ShotPlan
    index: int = Field(ge=1)


class ExpandShotResponse(BaseModel):
    status: Literal["ok"] = "ok"
    shot: Shot


# --------------------------------------------------------------------------- #
# B1：单镜微调
# --------------------------------------------------------------------------- #


class RefineRequest(BaseModel):
    shot: Shot
    instruction: str = Field(min_length=1, max_length=300)
    model: ModelName = "即梦 Jimeng"
    anchors: list[str] = Field(default_factory=list, max_length=12)
    character_anchors: list[CharacterAnchorIn] = Field(default_factory=list, max_length=8)


class RefineResponse(BaseModel):
    status: Literal["ok"] = "ok"
    shot: Shot


# --------------------------------------------------------------------------- #
# H1–H4：体检 / 连续性账本 / 自动修复
# --------------------------------------------------------------------------- #


class AuditRequest(BaseModel):
    shots: list[Shot] = Field(min_length=1, max_length=MAX_SHOTS)
    anchors: list[str] = Field(default_factory=list, max_length=12)
    character_anchors: list[CharacterAnchorIn] = Field(default_factory=list, max_length=8)
    platform: ModelName = "即梦 Jimeng"


class AuditResponse(BaseModel):
    status: Literal["ok"] = "ok"
    score: int = 100
    blocked: bool = False
    errors: int = 0
    warnings: int = 0
    infos: int = 0
    issues: list[AuditIssueOut] = Field(default_factory=list)
    severity_labels: dict[str, str] = Field(default_factory=dict)
    fix_labels: dict[str, str] = Field(default_factory=dict)


class CharacterRef(BaseModel):
    id: int
    name: str = ""


class ContinuityRequest(BaseModel):
    shots: list[Shot] = Field(min_length=1, max_length=MAX_SHOTS)
    #: 角色 id → 名字。前端直接把自己已经加载的资产列表传上来，后端不去反查。
    characters: list[CharacterRef] = Field(default_factory=list, max_length=24)


class ContinuityResponse(BaseModel):
    status: Literal["ok"] = "ok"
    schema_version: str = "recut.continuity/1"
    ledger: dict = Field(default_factory=dict)
    markdown: str = ""


class RepairRequest(BaseModel):
    shots: list[Shot] = Field(min_length=1, max_length=MAX_SHOTS)
    style: str = "燃向踩点"
    anchors: list[str] = Field(default_factory=list, max_length=12)
    character_anchors: list[CharacterAnchorIn] = Field(default_factory=list, max_length=8)
    model: ModelName = "即梦 Jimeng"
    #: auto 只做确定性补齐；llm 只做重写；both 先补再重写。
    strategy: Literal["auto", "llm", "both"] = "both"
    rounds: int = Field(default=2, ge=1, le=3)


class RepairApplied(BaseModel):
    shot_id: int
    actions: list[str] = Field(default_factory=list)


class RepairResponse(BaseModel):
    status: Literal["ok"] = "ok"
    shots: list[Shot] = Field(default_factory=list)
    before: AuditResponse = Field(default_factory=AuditResponse)
    after: AuditResponse = Field(default_factory=AuditResponse)
    rounds: int = 0
    llm_calls: int = 0
    mode: Literal["auto_only", "llm", "mixed"] = "auto_only"
    applied: list[RepairApplied] = Field(default_factory=list)
    note: str = ""


# --------------------------------------------------------------------------- #
# 归一化：把模型的自由输出收敛回契约
# --------------------------------------------------------------------------- #

_PALETTE_HINTS = (
    (("火", "爆", "轰", "高潮", "血", "红", "战斗", "battle", "fire", "explosion"), PALETTES[2]),
    (("冷", "夜", "蓝", "雨", "悬疑", "孤", "寂静", "night", "rain", "cold", "mystery"), PALETTES[1]),
)
_SCENE_HINTS = (
    (("火", "爆", "spark", "火星", "炸", "刃", "fight"), "sparks"),
    (("幕", "帘", "窗", "curtain", "布", "纱"), "curtain"),
)


def _as_text(value: object, fallback: str = "") -> str:
    if value is None:
        return fallback
    text = value if isinstance(value, str) else str(value)
    text = re.sub(r"\s+", " ", text).strip()
    return text or fallback


def _duration(value: object) -> str:
    found = re.search(r"\d+(?:\.\d+)?", _as_text(value))
    seconds = round(float(found.group())) if found else 4
    return f"{min(6, max(3, seconds)):02d}s"


def _scale(value: object) -> str:
    text = _as_text(value).upper()
    # 顺序有讲究：先判"极端"景别，否则 "extreme close-up" 会被 close 抢先命中。
    if "ECU" in text or "特写" in text or "EXTREME CLOSE" in text:
        return "特写 ECU"
    if "ELS" in text or "大远景" in text or "EXTREME WIDE" in text:
        return "大远景 ELS"
    if "CU" in text or "近景" in text or "CLOSE" in text:
        return "近景 CU"
    if "WS" in text or "全景" in text or "WIDE" in text:
        return "全景 WS"
    if "MS" in text or "中景" in text or "MEDIUM" in text:
        return "中景 MS"
    if "LS" in text or "远景" in text or "LONG SHOT" in text or "FULL SHOT" in text:
        return "远景 LS"
    return "中景 MS"


def _lens(value: object, scale: str) -> str:
    found = re.search(r"(\d{2,3})\s*mm", _as_text(value), re.IGNORECASE)
    if found:
        focal = int(found.group(1))
        nearest = min(LENSES, key=lambda option: abs(option - focal))
        return f"{nearest}mm"
    # 没有焦段就按景别给一个合理默认值。
    by_scale = {"大远景 ELS": 24, "远景 LS": 28, "全景 WS": 35, "中景 MS": 50, "近景 CU": 85, "特写 ECU": 85}
    return f"{by_scale.get(scale, 50)}mm"


def _palette(value: object, index: int, hint: str) -> str:
    text = _as_text(value)
    if text in PALETTES:
        return text
    haystack = f"{text} {hint}".lower()
    for keywords, palette in _PALETTE_HINTS:
        if any(keyword.lower() in haystack for keyword in keywords):
            return palette
    return PALETTES[index % len(PALETTES)]


def _scene(value: object, index: int, hint: str) -> str:
    text = _as_text(value).lower()
    if text in SCENES:
        return text
    haystack = f"{text} {hint}".lower()
    for keywords, scene in _SCENE_HINTS:
        if any(keyword.lower() in haystack for keyword in keywords):
            return scene
    return SCENES[index % len(SCENES)]


def normalize_shot(raw: dict, index: int) -> dict:
    """把单个镜头的原始字典收敛成可直接交给 Shot 校验的形状。"""
    title = _as_text(raw.get("title")) or f"镜头 {index + 1}"
    description = _as_text(raw.get("description"))
    prompt = _as_text(raw.get("prompt"))
    runway_prompt = _as_text(raw.get("runwayPrompt"))
    # 两种提示词只要有一个缺失就互补，避免前端切换模型时出现空卡片。
    prompt = prompt or runway_prompt
    runway_prompt = runway_prompt or prompt

    hint = f"{title} {description} {prompt}"
    scale = _scale(raw.get("scale"))
    return {
        "id": index + 1,
        "duration": _duration(raw.get("duration")),
        "scale": scale,
        "lens": _lens(raw.get("lens"), scale),
        "move": _as_text(raw.get("move"), "缓慢横移 Truck"),
        "title": title[:60],
        "description": description,
        "prompt": prompt,
        "runwayPrompt": runway_prompt,
        "edit": "",
        "palette": _palette(raw.get("palette"), index, hint),
        "scene": _scene(raw.get("scene"), index, hint),
    }


def parse_shots_payload(payload: object, limit: int = MAX_SHOTS) -> list[Shot]:
    """解析模型返回的 shots 负载；结构不可用时抛 ValueError。"""
    if isinstance(payload, dict):
        raw_shots = payload.get("shots")
    elif isinstance(payload, list):
        raw_shots = payload
    else:
        raise ValueError("响应不是 JSON 对象或数组")
    if not isinstance(raw_shots, list) or not raw_shots:
        raise ValueError("响应中缺少非空的 shots 数组")

    shots: list[Shot] = []
    for index, item in enumerate(raw_shots[:limit]):
        if not isinstance(item, dict):
            continue
        try:
            shots.append(Shot(**normalize_shot(item, index)))
        except ValidationError as exc:
            raise ValueError(f"第 {index + 1} 个镜头字段不合法：{exc}") from exc
    if not shots:
        raise ValueError("shots 中没有可用的镜头")
    return shots


# --------------------------------------------------------------------------- #
# 镜头计划（B4 阶段一）的归一化
# --------------------------------------------------------------------------- #


def normalize_planned_shot(raw: dict, index: int) -> dict:
    scale = _scale(raw.get("scale"))
    return {
        "index": index,
        "duration": _duration(raw.get("duration")),
        "scale": scale,
        "lens": _lens(raw.get("lens"), scale),
        "move": _as_text(raw.get("move"), "固定机位 Static"),
        "purpose": _as_text(raw.get("purpose"))[:60],
    }


def parse_plan_payload(payload: object, limit: int = MAX_SHOTS) -> "ShotPlan":
    """把模型返回的镜头计划收敛成契约。

    `total_seconds` 由各镜时长求和得出，不采信模型自己算的数字。
    """
    if not isinstance(payload, dict):
        raise ValueError("计划响应不是 JSON 对象")
    raw_shots = payload.get("shots")
    if not isinstance(raw_shots, list) or not raw_shots:
        raise ValueError("计划中缺少非空的 shots 数组")

    planned: list[PlannedShot] = []
    for index, item in enumerate(raw_shots[:limit], start=1):
        if not isinstance(item, dict):
            continue
        try:
            planned.append(PlannedShot(**normalize_planned_shot(item, index)))
        except ValidationError as exc:
            raise ValueError(f"第 {index} 个计划镜头字段不合法：{exc}") from exc
    if not planned:
        raise ValueError("计划中没有可用的镜头")

    total = sum(int(shot.duration[:2]) for shot in planned)
    return ShotPlan(
        total_seconds=total,
        narrative=_as_text(payload.get("narrative"))[:200],
        shots=planned,
    )


def parse_single_shot(payload: object, index: int = 1) -> Shot:
    """解析单镜返回（B1 微调与 B4 逐镜展开共用）。"""
    raw = payload
    if isinstance(payload, dict) and isinstance(payload.get("shot"), dict):
        raw = payload["shot"]
    if not isinstance(raw, dict):
        raise ValueError("单镜响应不是 JSON 对象")
    try:
        return Shot(**normalize_shot(raw, index - 1))
    except ValidationError as exc:
        raise ValueError(f"镜头字段不合法：{exc}") from exc
