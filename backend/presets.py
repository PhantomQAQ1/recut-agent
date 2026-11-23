"""角色资产库的初始预设——单一数据源。

这些内容原本硬编码在前端 App.vue 右栏模板里；抽到这里之后，
播种、重置、测试共用同一份定义，不再两处维护。

标签分类沿用界面上的分组，另外新增 `appearance`（外观）：
角色卡上原本的「棕色毛发/金色头箍/玄铁甲胄」是外观属性，
混进「人物」组会让「天命人」和「棕色毛发」并排出现，语义不对。

G1 人物锚点在此补两件事：
- `prompt_token`：标签的英文提示词 token。中文 `name` 给人看，
  英文 token 给模型用，避免中文词污染 runwayPrompt。
- `lock_level`：注入强度。见 `TAG_LOCK_LEVELS` 与 `DEFAULT_LOCK_BY_CATEGORY`。
"""

from __future__ import annotations

from dataclasses import dataclass

TAG_CATEGORIES: tuple[str, ...] = ("character", "emotion", "palette", "lighting", "appearance")
TAG_TONES: tuple[str, ...] = ("amber", "violet", "rose", "indigo", "neutral")

# 锁定级别决定标签怎么进提示词：
# - immutable：跨镜头绝不能变的外观（头箍、毛色、甲胄），每镜全量注入
# - identity ：角色身份词，与角色名一起注入
# - mutable  ：随叙事变化的状态（情绪、伤势），只在绑定该角色的镜头注入
# - style    ：画面风格（色调、光影），不进人物锚点，交给项目级风格，
#              否则每一镜的光影都被锁死，画面会很僵
TAG_LOCK_LEVELS: tuple[str, ...] = ("immutable", "identity", "mutable", "style")

LOCK_LABELS: dict[str, str] = {
    "immutable": "不可变",
    "identity": "身份",
    "mutable": "可变",
    "style": "风格",
}

CATEGORY_LABELS: dict[str, str] = {
    "character": "人物",
    "emotion": "情绪",
    "palette": "色调",
    "lighting": "光影",
    "appearance": "外观",
}

# 新建标签时按分组给默认锁级，用户仍可在标签面板里改。
DEFAULT_LOCK_BY_CATEGORY: dict[str, str] = {
    "character": "identity",
    "appearance": "immutable",
    "emotion": "mutable",
    "palette": "style",
    "lighting": "style",
}


def default_lock_level(category: str) -> str:
    return DEFAULT_LOCK_BY_CATEGORY.get(category, "style")


@dataclass(frozen=True)
class PresetTag:
    name: str
    category: str
    tone: str
    prompt_token: str = ""
    lock_level: str = ""

    @property
    def lock(self) -> str:
        return self.lock_level or default_lock_level(self.category)


@dataclass(frozen=True)
class PresetCharacter:
    name: str
    role_label: str
    description: str
    prompt_anchor: str
    tone: str
    tags: tuple[str, ...]


PRESET_TAGS: tuple[PresetTag, ...] = (
    # 人物（identity：注入身份，不描述外观细节）
    PresetTag("天命人", "character", "amber", "the destined one, monkey warrior"),
    PresetTag("神秘身影", "character", "neutral", "mysterious figure"),
    PresetTag("古戏班", "character", "neutral", "ancient opera troupe"),
    # 情绪（mutable：允许随叙事变化）
    PresetTag("诡谲", "emotion", "violet", "eerie, uncanny mood"),
    PresetTag("热血", "emotion", "rose", "fervent, adrenaline-charged"),
    PresetTag("悬念", "emotion", "neutral", "suspenseful tension"),
    # 色调（style：不进人物锚点）
    PresetTag("琥珀金", "palette", "amber", "amber gold color grading"),
    PresetTag("暮色蓝", "palette", "indigo", "dusk blue color grading"),
    PresetTag("胶片质感", "palette", "neutral", "analog film grain"),
    # 光影（style）
    PresetTag("逆光剪影", "lighting", "rose", "backlit silhouette"),
    PresetTag("体积光", "lighting", "neutral", "volumetric god rays"),
    # 外观（immutable：跨镜头必须保持一致，这是防人物突变的核心）
    PresetTag("棕色毛发", "appearance", "amber", "brown fur"),
    PresetTag("金色头箍", "appearance", "amber", "golden circlet"),
    PresetTag("玄铁甲胄", "appearance", "neutral", "dark iron armor"),
)

PRESET_CHARACTERS: tuple[PresetCharacter, ...] = (
    PresetCharacter(
        name="天命人",
        role_label="齐天大圣 · 核心角色",
        description="跨镜头视觉规范已建立",
        prompt_anchor="golden circlet, monkey warrior, brown fur",
        tone="amber",
        tags=("棕色毛发", "金色头箍", "玄铁甲胄"),
    ),
)
