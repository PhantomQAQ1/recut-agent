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


LEGACY_TAGS: tuple[PresetTag, ...] = (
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

DEMO_TAGS: tuple[PresetTag, ...] = (
    PresetTag("月光氛围", "lighting", "indigo", "moonlit atmosphere"),
    PresetTag("银白发色", "appearance", "neutral", "silver hair"),
    PresetTag("深色斗篷", "appearance", "neutral", "dark travel cloak"),
    PresetTag("沙漠金色", "palette", "amber", "desert gold palette"),
    PresetTag("青铜护甲", "appearance", "amber", "bronze armor"),
    PresetTag("红色围巾", "appearance", "rose", "red scarf"),
    PresetTag("雨夜街景", "lighting", "indigo", "rainy city at night"),
    PresetTag("深色风衣", "appearance", "neutral", "charcoal trench coat"),
    PresetTag("冷静观察", "emotion", "neutral", "calm observant expression"),
    PresetTag("鲜明服饰", "appearance", "rose", "vivid streetwear"),
    PresetTag("动感姿态", "lighting", "rose", "dynamic movement"),
    PresetTag("自信笑容", "emotion", "rose", "confident smile"),
    PresetTag("白色宇航服", "appearance", "neutral", "white EVA suit"),
    PresetTag("任务徽章", "appearance", "indigo", "mission patches"),
    PresetTag("专注神情", "emotion", "indigo", "focused expression"),
    PresetTag("细微电路纹", "appearance", "violet", "subtle circuitry"),
    PresetTag("未来外套", "appearance", "neutral", "futuristic coat"),
    PresetTag("温和神情", "emotion", "neutral", "gentle expression"),
    PresetTag("苔绿色斗篷", "appearance", "neutral", "moss green cloak"),
    PresetTag("植物挎包", "appearance", "amber", "botanical satchel"),
    PresetTag("温和目光", "emotion", "neutral", "kind eyes"),
)

LEGACY_CHARACTERS: tuple[PresetCharacter, ...] = (
    PresetCharacter(
        name="天命人",
        role_label="齐天大圣 · 核心角色",
        description="东方神话战士，跨镜头保持棕色毛发、金箍与深色甲胄。",
        prompt_anchor="golden circlet, monkey warrior, brown fur",
        tone="amber",
        tags=("棕色毛发", "金色头箍", "玄铁甲胄"),
    ),
)

DEMO_CHARACTERS: tuple[PresetCharacter, ...] = (
    PresetCharacter(
        name="月影剑客",
        role_label="奇幻 · 主角",
        description="冷静克制的旅人剑士，适合夜行、探索与对决场景。",
        prompt_anchor="moonlit swordswoman, silver hair, dark travel cloak, calm gaze",
        tone="indigo",
        tags=("月光氛围", "银白发色", "深色斗篷"),
    ),
    PresetCharacter(
        name="赤砂守卫",
        role_label="奇幻 · 守护者",
        description="沙漠遗迹的守卫者，适合冒险、守城与史诗场景。",
        prompt_anchor="desert guardian, bronze armor, red scarf, weathered face",
        tone="amber",
        tags=("沙漠金色", "青铜护甲", "红色围巾"),
    ),
    PresetCharacter(
        name="雾都侦探",
        role_label="现代 · 调查者",
        description="擅长观察线索的城市侦探，适合悬疑与追踪叙事。",
        prompt_anchor="urban detective, charcoal coat, observant eyes, rainy city",
        tone="neutral",
        tags=("雨夜街景", "深色风衣", "冷静观察"),
    ),
    PresetCharacter(
        name="街头舞者",
        role_label="现代 · 表演者",
        description="自信灵动的街头舞者，适合音乐、练习与舞台镜头。",
        prompt_anchor="street dancer, vivid jacket, dynamic pose, confident smile",
        tone="rose",
        tags=("鲜明服饰", "动感姿态", "自信笑容"),
    ),
    PresetCharacter(
        name="星际勘探员",
        role_label="科幻 · 探索者",
        description="执行远行任务的太空勘探员，适合舱外与异星探索场景。",
        prompt_anchor="space explorer, white EVA suit, mission patches, focused expression",
        tone="indigo",
        tags=("白色宇航服", "任务徽章", "专注神情"),
    ),
    PresetCharacter(
        name="仿生向导",
        role_label="科幻 · 向导",
        description="陪伴人类穿越未来城市的仿生向导，适合科幻日常与剧情镜头。",
        prompt_anchor="android guide, subtle circuitry, elegant coat, gentle expression",
        tone="violet",
        tags=("细微电路纹", "未来外套", "温和神情"),
    ),
    PresetCharacter(
        name="森林药师",
        role_label="奇幻 · 支援角色",
        description="熟悉草药与森林传说的旅途药师，适合治愈与自然主题。",
        prompt_anchor="forest herbalist, moss green cloak, botanical satchel, kind eyes",
        tone="neutral",
        tags=("苔绿色斗篷", "植物挎包", "温和目光"),
    ),
)

PRESET_TAGS = LEGACY_TAGS + DEMO_TAGS
PRESET_CHARACTERS = LEGACY_CHARACTERS + DEMO_CHARACTERS
