"""G1 人物锚点：把素材库的人物资产编译成可注入提示词的结构化锚点。

为什么需要这一层
----------------
跨镜头的人物突变有三个成因：
1. 标签只有中文名，没法进英文提示词，于是"金色头箍"这类外观约束从未真正到达模型；
2. 锚点不分层——表情、光影和"永远戴着头箍"同权重，模型会自由取舍；
3. 注入是项目级的，展开第 5 镜时把所有角色的锚点一起灌进去，模型分不清该画谁。

本模块是**唯一**的锚点编译入口：后端四条提示词链路（生成 / 计划 / 展开 / 微调）
与反向视觉链路都从这里取锚点，前端只做展示。

编译口径
--------
- `immutable`：跨镜头绝不能变的外观，来自 `lock_level == "immutable"` 的标签，
  再并入角色自己的 `prompt_anchor`（历史字段，逗号分隔英文串）。**每镜全量注入。**
- `identity`：角色身份词，来自 `lock_level == "identity"` 的标签。
- `mutable`：随叙事变化的状态，来自 `lock_level == "mutable"` 的标签，注入时标明"可变"。
- `style` 级标签不进人物锚点，否则每镜光影都被锁死，画面会僵。

裁剪优先级：immutable > identity > mutable。锚点挤占提示词权重，宁缺毋滥。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

import assets_repo
from assets_repo import Character, Tag

# 单角色的 token 上限。超过这个数，模型会开始无视后面的词。
MAX_IMMUTABLE = 8
MAX_IDENTITY = 3
MAX_MUTABLE = 4
# 一个镜头最多注入几个角色的锚点。再多，提示词就只剩锚点了。
MAX_CHARACTERS_PER_SHOT = 4

ANCHOR_SCHEMA = "recut.character-anchor/1"


@dataclass(frozen=True)
class TokenSource:
    """一个 token 从哪来——前端要展示"这个词来自哪个标签"。"""

    token: str
    label: str
    lock_level: str
    tag_id: int | None = None

    def public(self) -> dict[str, Any]:
        return {
            "token": self.token,
            "label": self.label,
            "lock_level": self.lock_level,
            "tag_id": self.tag_id,
        }


@dataclass(frozen=True)
class CharacterAnchor:
    """单个角色编译后的锚点。字段与 forward_agent.models.CharacterAnchor 对齐。"""

    character_id: int
    name: str
    immutable: tuple[str, ...] = ()
    identity: tuple[str, ...] = ()
    mutable: tuple[str, ...] = ()
    sources: tuple[TokenSource, ...] = field(default=())
    is_project_extra: bool = False

    def public(self) -> dict[str, Any]:
        return {
            "character_id": self.character_id,
            "name": self.name,
            "immutable": list(self.immutable),
            "identity": list(self.identity),
            "mutable": list(self.mutable),
            "sources": [item.public() for item in self.sources],
        }

    @property
    def is_empty(self) -> bool:
        return not (self.immutable or self.identity or self.mutable)


def _split_anchor_field(raw: str) -> list[str]:
    """拆角色的 `prompt_anchor`：逗号分隔，中英文逗号都认。"""
    text = (raw or "").replace("，", ",")
    return [item.strip() for item in text.split(",") if item.strip()]


def _dedupe(items: Iterable[str]) -> list[str]:
    """按归一化键去重并保序。

    复用 `assets_repo.normalize_key`，让"golden circlet"和"Golden  Circlet"
    命中同一个 token——与标签去重口径保持一致。
    """
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        text = item.strip()
        if not text:
            continue
        key = assets_repo.normalize_key(text)
        if key in seen:
            continue
        seen.add(key)
        result.append(text)
    return result


def compile_character(character: Character) -> CharacterAnchor:
    """把一个角色资产编译成锚点。

    注意 `prompt_anchor` 并入 immutable 而不是单独一层：它在 v1 里就是
    "跨镜头必须保持的外观"，语义与 immutable 标签一致，合并后口径更单一。
    """
    buckets: dict[str, list[str]] = {"immutable": [], "identity": [], "mutable": []}
    sources: list[TokenSource] = []

    for tag in character.tags:
        if not isinstance(tag, Tag) or not tag.anchors_prompt:
            continue
        token = tag.prompt_token.strip()
        buckets[tag.lock_level].append(token)
        sources.append(
            TokenSource(token=token, label=tag.name, lock_level=tag.lock_level, tag_id=tag.id)
        )

    # 角色自带的 prompt_anchor 视为 immutable，来源标为角色本身。
    for token in _split_anchor_field(character.prompt_anchor):
        buckets["immutable"].append(token)
        sources.append(
            TokenSource(token=token, label=f"{character.name} · 锚点字段", lock_level="immutable")
        )

    immutable = _dedupe(buckets["immutable"])[:MAX_IMMUTABLE]
    identity = _dedupe(buckets["identity"])[:MAX_IDENTITY]
    mutable = _dedupe(buckets["mutable"])[:MAX_MUTABLE]

    kept = {assets_repo.normalize_key(t) for t in immutable + identity + mutable}
    return CharacterAnchor(
        character_id=character.id,
        name=character.name,
        immutable=tuple(immutable),
        identity=tuple(identity),
        mutable=tuple(mutable),
        sources=tuple(
            item for item in sources if assets_repo.normalize_key(item.token) in kept
        ),
    )


def compile_characters(characters: Sequence[Character]) -> list[CharacterAnchor]:
    anchors = [compile_character(item) for item in characters]
    return [anchor for anchor in anchors if not anchor.is_empty]


# --------------------------------------------------------------------------- #
# 渲染：独立锚点块
# --------------------------------------------------------------------------- #

BLOCK_HEADER = "【人物锚点 · 不得改写】"
BLOCK_FOOTER = (
    "以上「固定外观」必须在本镜提示词中原样出现（中文提示词也保留英文 token），"
    "不得替换、省略或改写；「可变状态」可按剧情调整。"
)


def render_block(anchors: Sequence[CharacterAnchor]) -> str:
    """渲染独立锚点块。

    选择独立块而不是硬前缀：硬前缀（"prompt 必须以锚点开头"）会让每条提示词
    都以一串英文 token 开场，文案僵硬且容易被模型改写成同义词。独立块把约束
    与画面描述分开，位置自由但必须全部出现。
    """
    usable = [anchor for anchor in anchors if not anchor.is_empty]
    if not usable:
        return ""

    lines = [BLOCK_HEADER]
    project = [anchor for anchor in usable if anchor.is_project_extra]
    characters = [anchor for anchor in usable if not anchor.is_project_extra]
    for anchor in project + characters[:MAX_CHARACTERS_PER_SHOT]:
        if anchor.is_project_extra:
            lines.append(f"- 项目补充词：{', '.join(anchor.immutable)}")
            continue
        lines.append(f"- 角色「{anchor.name}」")
        if anchor.identity:
            lines.append(f"  身份：{', '.join(anchor.identity)}")
        if anchor.immutable:
            lines.append(f"  固定外观（每镜必须出现）：{', '.join(anchor.immutable)}")
        if anchor.mutable:
            lines.append(f"  可变状态（可随剧情调整）：{', '.join(anchor.mutable)}")
    lines.append(BLOCK_FOOTER)
    return "\n".join(lines)


def render_not_do(anchors: Sequence[CharacterAnchor]) -> str:
    """Not-Do 清单：把"不要改外观"写成显式否定，模型对否定句更敏感。"""
    names = [anchor.name for anchor in anchors if anchor.immutable and not anchor.is_project_extra]
    if not names:
        return ""
    joined = "、".join(names[:MAX_CHARACTERS_PER_SHOT])
    return (
        f"Not Do：不要改变{joined}的固定外观特征；"
        "不要把同一角色画成不同人；不要新增未在锚点中出现的人物角色。"
    )


def anchor_tokens(anchors: Sequence[CharacterAnchor]) -> list[str]:
    """摊平成扁平 token 列表，用于兼容老的 `anchors: list[str]` 字段。"""
    flat: list[str] = []
    for anchor in anchors:
        flat.extend(anchor.immutable)
        flat.extend(anchor.identity)
    return _dedupe(flat)


def select_for_shot(
    anchors: Sequence[CharacterAnchor], character_ids: Sequence[int] | None
) -> list[CharacterAnchor]:
    """按镜头绑定过滤锚点——这是解决"展开某一镜却混入别的角色"的关键一步。

    缺失绑定（None）继承项目级锚点；显式空列表表示没有角色。
    """
    if character_ids is None:
        return list(anchors)
    ids = [int(item) for item in character_ids]
    order = {cid: index for index, cid in enumerate(ids)}
    picked = [anchor for anchor in anchors if anchor.character_id in order]
    picked.sort(key=lambda anchor: order[anchor.character_id])
    return picked


# --------------------------------------------------------------------------- #
# 请求适配：结构化锚点优先，扁平 anchors 兜底
# --------------------------------------------------------------------------- #


def from_payload(payload: Sequence[Any]) -> list[CharacterAnchor]:
    """把请求里的 `character_anchors` 转成内部锚点对象。"""
    anchors: list[CharacterAnchor] = []
    for item in payload:
        immutable = tuple(_dedupe(getattr(item, "immutable", []) or [])[:MAX_IMMUTABLE])
        identity = tuple(_dedupe(getattr(item, "identity", []) or [])[:MAX_IDENTITY])
        mutable = tuple(_dedupe(getattr(item, "mutable", []) or [])[:MAX_MUTABLE])
        if not (immutable or identity or mutable):
            continue
        anchors.append(
            CharacterAnchor(
                character_id=int(getattr(item, "character_id", 0) or 0),
                name=(getattr(item, "name", "") or "").strip() or "未命名角色",
                immutable=immutable,
                identity=identity,
                mutable=mutable,
            )
        )
    return anchors


def from_flat(tokens: Sequence[str]) -> list[CharacterAnchor]:
    """兼容老的扁平 `anchors`：合成一个匿名角色，全部当 immutable。

    这样老项目（以及只传 anchors 的外部调用）也能走同一套锚点块渲染，
    注入格式保持单一，不需要在提示词里维护两种写法。
    """
    items = _dedupe(tokens)[:MAX_IMMUTABLE]
    if not items:
        return []
    return [
        CharacterAnchor(character_id=0, name="主要角色", immutable=tuple(items))
    ]


def resolve(
    structured: Sequence[Any], flat: Sequence[str], character_ids: Sequence[int] | None = None
) -> list[CharacterAnchor]:
    """合并项目补充词与人物锚点，按镜头绑定筛选人物。

    flat 可能包含所有角色的三层词：先基于完整角色集排除这些词，
    再筛选镜头角色，防止未绑定角色泄漏或可变状态变成固定词。
    无结构化角色时沿用旧的匿名角色及镜头绑定语义。
    """
    anchors = from_payload(structured)
    if not structured:
        return select_for_shot(from_flat(flat), character_ids)
    # 使用截断前的原始词，避免超过各层上限的角色词被误认作项目补充词。
    known = {
        assets_repo.normalize_key(token.strip())
        for item in structured
        for level in ("immutable", "identity", "mutable")
        for token in (getattr(item, level, None) or [])
        if token.strip()
    }
    extras = [token for token in _dedupe(flat) if assets_repo.normalize_key(token) not in known]
    selected = select_for_shot(anchors, character_ids)
    if extras:
        selected.append(CharacterAnchor(character_id=0, name="项目补充词", immutable=tuple(extras), is_project_extra=True))
    return selected


def render_for_prompt(
    structured: Sequence[Any], flat: Sequence[str], character_ids: Sequence[int] | None = None
) -> str:
    """直接产出可拼进提示词的锚点段落（锚点块 + Not-Do）。

    没有任何锚点时返回一句提示，让模型自行提炼并在后续镜头保持一致——
    这比留空更安全，留空时模型每镜都会重新想象人物长相。
    """
    anchors = resolve(structured, flat, character_ids)
    if not anchors:
        if character_ids is not None:
            return ""
        return (
            "【人物锚点 · 不得改写】\n"
            "- 用户未提供人物锚点：请自行提炼 1-2 个核心外观特征，"
            "并在之后的每一个镜头中保持完全一致。"
        )
    parts = [render_block(anchors)]
    not_do = render_not_do(anchors)
    if not_do:
        parts.append(not_do)
    return "\n".join(parts)
