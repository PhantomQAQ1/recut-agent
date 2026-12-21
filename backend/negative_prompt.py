"""负向提示词拼装。

参考 PenShot 的做法：把「不要出现什么」也变成确定性拼装，而不是让模型自由发挥。
负向词只描述**要避免的失败模式**（换脸、多指、字幕、水印……），不复述正向词——
复述正向词是最常见的负向词错误，效果是把不该压的东西也压掉了。

三条原则：

1. 有依据才加。没有人设锚点就不写「保持人设」，没有首帧就不写「不改构图」，
   镜里只有一个人就不写「避免多出人物」。
2. 按优先级拼接。人设 > 首帧 > 人体 > 画面杂物 > 构图 > 群演 > 画风，
   超长时从尾部丢弃，保证真正致命的约束永远在。
3. 不跨语言。中文平台给中文负向词，英文平台给英文负向词。

这个模块不联网、不调模型，只做字符串拼装，便于测试与复用。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from prompt_builder import _trim_to, profile_for

#: 负向词长度上限。平台的负向段通常比正向短，而且负向词越堆越容易误伤，
#: 所以这里给一个远小于正向预算的上限，超长按优先级裁剪。
NEGATIVE_LIMITS: dict[str, int] = {"zh": 170, "en": 240}

#: 判断负向词是否适用时需要看的镜头事实。
IDENTITY = "identity"
REFERENCE = "reference"
ANATOMY = "anatomy"
ARTIFACT = "artifact"
COMPOSITION = "composition"
CAST = "cast"
STYLE = "style"

#: 只在特定条件下出现的分组。
_CONDITIONAL = {IDENTITY, REFERENCE, COMPOSITION, CAST}


@dataclass(frozen=True)
class Block:
    kind: str
    zh: str
    en: str


#: 顺序即优先级：越靠前越先保留，超长时从尾部裁剪。
BLOCKS: tuple[Block, ...] = (
    Block(
        IDENTITY,
        "改变人物固定外观，把同一角色画成不同的人，新增未在锚点中出现的人物",
        "changing a character's fixed appearance, redesigning a character between shots, "
        "adding characters that are not in the anchors",
    ),
    Block(
        REFERENCE,
        "偏离首帧的构图与服装，重设人物五官",
        "deviating from the first frame composition or costume, redesigning facial features",
    ),
    # 人体结构是出片率最直接的敌人，所有镜头都加。
    Block(ANATOMY, "多余的手指，断肢，畸形的脸，扭曲的关节", "extra fingers, missing limbs, deformed face, twisted joints"),
    # 短剧观众最恨的「不是镜头里的东西」。
    Block(ARTIFACT, "字幕，水印，logo，边框，拼贴分屏", "subtitles, captions, watermark, logo, borders, collage grid"),
    # 有运镜才需要约束构图；固定镜头本来就不该被压。
    Block(
        COMPOSITION,
        "构图混乱，主体不清晰，镜头轴线跳跃",
        "confusing composition, unclear subject, jumping the camera axis",
    ),
    # 两个人以上同框才需要防穿模。
    Block(CAST, "人物站位重叠，互相穿模", "overlapping characters, intersecting bodies"),
    # 这里的词是按 ReCut 现有的演示片调性挑的，换成写实广告需要改这一条。
    Block(STYLE, "卡通，插画，3D 渲染，塑料感皮肤", "cartoon, illustration, 3d render, plastic skin"),
)


@dataclass
class NegativePrompt:
    """一镜的负向提示词（中英双份）。"""

    zh: str = ""
    en: str = ""
    blocks: list[str] = field(default_factory=list)
    truncated: bool = False

    def public(self) -> dict[str, object]:
        return {
            "zh": self.zh,
            "en": self.en,
            "blocks": list(self.blocks),
            "truncated": self.truncated,
        }


def _has_move(shot) -> bool:
    move = str(getattr(shot, "move", "") or "").strip().lower()
    if not move:
        return False
    # move 是「中文 English」双写，比如「固定机位 Static」，所以按子串判断。
    return not any(marker in move for marker in ("固定", "静止", "static", "locked", "none"))


def applicable(
    shot,
    *,
    has_characters: bool | None = None,
    has_reference: bool | None = None,
) -> set[str]:
    """这个镜头需要哪些负向词组。显式传入的 ``has_*`` 优先于镜头自身字段。"""

    character_ids = list(getattr(shot, "character_ids", None) or [])
    if has_characters is None:
        has_characters = bool(character_ids)
    if has_reference is None:
        has_reference = getattr(shot, "reference_image_id", None) is not None

    kinds = {ANATOMY, ARTIFACT, STYLE}
    if has_characters:
        kinds.add(IDENTITY)
    if has_reference:
        kinds.add(REFERENCE)
    if _has_move(shot):
        kinds.add(COMPOSITION)
    if len(character_ids) >= 2:
        kinds.add(CAST)
    return kinds


def _join(parts: Iterable[str], separator: str) -> str:
    return separator.join(part for part in parts if part)


def compose(
    shot,
    *,
    has_characters: bool | None = None,
    has_reference: bool | None = None,
    limit_zh: int = NEGATIVE_LIMITS["zh"],
    limit_en: int = NEGATIVE_LIMITS["en"],
) -> NegativePrompt:
    """按镜头的实际条件拼一段负向词。"""

    kinds = applicable(shot, has_characters=has_characters, has_reference=has_reference)
    picked = [block for block in BLOCKS if block.kind in kinds]

    zh, cut_zh = _trim_to(_join((block.zh for block in picked), "，"), limit_zh)
    en, cut_en = _trim_to(_join((block.en for block in picked), ", "), limit_en)

    return NegativePrompt(zh=zh, en=en, blocks=[block.kind for block in picked], truncated=cut_zh or cut_en)


def for_shot(shot, *, has_characters: bool | None = None, has_reference: bool | None = None) -> NegativePrompt:
    """从 Shot 直接拼负向词（依据全在 Shot 自身上）。"""

    return compose(shot, has_characters=has_characters, has_reference=has_reference)


def attach(
    shot,
    *,
    has_characters: bool | None = None,
    has_reference: bool | None = None,
    platform: str | None = None,
):
    """返回补好 ``negativePrompt`` 的镜头副本；已有内容则原样保留。

    ``negativePrompt`` 是单字段，所以按平台语言落一种：英文平台存英文，
    免得前端把中文负向词贴进 Runway 的框里。需要另一种语言时用 ``for_platform``。
    """

    if str(getattr(shot, "negativePrompt", "") or "").strip():
        return shot
    negative = compose(shot, has_characters=has_characters, has_reference=has_reference)
    text = negative.en if profile_for(platform).language == "en" else negative.zh
    return shot.model_copy(update={"negativePrompt": text})


def for_platform(shot, *, platform: str | None = None, **kwargs) -> str:
    """按平台语言挑中/英负向词，供平台变体拼接使用。"""

    negative = compose(shot, **kwargs)
    if profile_for(platform).language == "en":
        return negative.en
    return negative.zh


def append_to(text: str, negative: str, *, platform: str | None = None) -> str:
    """把负向词接到正向词后面（平台不支持独立负向段时的兜底形态）。"""

    negative = negative.strip()
    if not negative:
        return text
    if profile_for(platform).language == "en":
        return f"{text}, avoid: {negative}"
    return f"{text}；不要出现：{negative}"
