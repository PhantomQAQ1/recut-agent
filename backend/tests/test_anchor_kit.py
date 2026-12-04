"""G1 人物锚点：标签编译、锁级、镜头级过滤与注入渲染。"""

from __future__ import annotations

import anchor_kit
import presets
from assets_repo import Character, Tag


def tag(
    tag_id: int,
    name: str,
    *,
    token: str,
    lock: str,
    enabled: bool = True,
    category: str = "appearance",
) -> Tag:
    return Tag(
        id=tag_id,
        name=name,
        category=category,
        tone="neutral",
        prompt_token=token,
        lock_level=lock,
        anchor_enabled=enabled,
    )


def character(tags: tuple[Tag, ...], *, prompt_anchor: str = "", name: str = "天命人") -> Character:
    return Character(
        id=1,
        name=name,
        role_label="",
        description="",
        consistency=None,
        prompt_anchor=prompt_anchor,
        tone="amber",
        version=1,
        tags=tags,
        created_at="2026-01-01T00:00:00",
        updated_at="2026-01-01T00:00:00",
    )


# --------------------------------------------------------------------------- #
# 编译：锁级分层
# --------------------------------------------------------------------------- #


def test_tags_are_bucketed_by_lock_level():
    subject = character(
        (
            tag(1, "金色头箍", token="golden circlet", lock="immutable"),
            tag(2, "天命人", token="the destined one", lock="identity", category="character"),
            tag(3, "热血", token="fervent", lock="mutable", category="emotion"),
            tag(4, "琥珀金", token="amber grading", lock="style", category="palette"),
        )
    )
    anchor = anchor_kit.compile_character(subject)

    assert anchor.immutable == ("golden circlet",)
    assert anchor.identity == ("the destined one",)
    assert anchor.mutable == ("fervent",)
    # style 级标签不进人物锚点，否则每镜光影都被锁死
    assert "amber grading" not in anchor_kit.anchor_tokens([anchor])


def test_style_and_tokenless_tags_never_inject():
    subject = character(
        (
            tag(1, "只做筛选", token="", lock="immutable"),
            tag(2, "被关掉", token="disabled token", lock="immutable", enabled=False),
            tag(3, "胶片质感", token="film grain", lock="style", category="palette"),
        )
    )
    anchor = anchor_kit.compile_character(subject)
    assert anchor.is_empty


def test_prompt_anchor_field_merges_into_immutable():
    subject = character((), prompt_anchor="golden circlet, brown fur")
    anchor = anchor_kit.compile_character(subject)
    assert anchor.immutable == ("golden circlet", "brown fur")


def test_tokens_are_deduped_across_tag_and_anchor_field():
    """标签与 prompt_anchor 重复时只保留一份，口径与标签去重一致。"""
    subject = character(
        (tag(1, "金色头箍", token="golden circlet", lock="immutable"),),
        prompt_anchor="Golden  Circlet, brown fur",
    )
    anchor = anchor_kit.compile_character(subject)
    assert anchor.immutable == ("golden circlet", "brown fur")


def test_immutable_tokens_are_capped():
    tags = tuple(
        tag(index, f"标签{index}", token=f"token-{index}", lock="immutable")
        for index in range(1, anchor_kit.MAX_IMMUTABLE + 4)
    )
    anchor = anchor_kit.compile_character(character(tags))
    assert len(anchor.immutable) == anchor_kit.MAX_IMMUTABLE


def test_sources_report_origin_label():
    subject = character((tag(7, "金色头箍", token="golden circlet", lock="immutable"),))
    anchor = anchor_kit.compile_character(subject)
    assert [(item.token, item.label, item.tag_id) for item in anchor.sources] == [
        ("golden circlet", "金色头箍", 7)
    ]


def test_empty_anchors_are_dropped_from_list():
    empty = character((tag(1, "筛选用", token="", lock="immutable"),), name="甲")
    assert anchor_kit.compile_characters([empty]) == []


# --------------------------------------------------------------------------- #
# 镜头级过滤
# --------------------------------------------------------------------------- #


def anchor_of(cid: int, name: str, token: str) -> anchor_kit.CharacterAnchor:
    return anchor_kit.CharacterAnchor(character_id=cid, name=name, immutable=(token,))


def test_select_for_shot_filters_by_binding():
    a = anchor_of(1, "天命人", "golden circlet")
    b = anchor_of(2, "神秘身影", "hooded cloak")
    picked = anchor_kit.select_for_shot([a, b], [2])
    assert [item.name for item in picked] == ["神秘身影"]


def test_select_for_shot_without_binding_keeps_all():
    """老项目没有 character_ids：退回项目级注入，不能一下子丢掉全部锚点。"""
    a = anchor_of(1, "天命人", "golden circlet")
    b = anchor_of(2, "神秘身影", "hooded cloak")
    assert len(anchor_kit.select_for_shot([a, b], None)) == 2
    assert anchor_kit.select_for_shot([a, b], []) == []
    assert anchor_kit.render_for_prompt([], ["golden circlet"], []) == ""


def test_select_for_shot_follows_binding_order():
    a = anchor_of(1, "甲", "t1")
    b = anchor_of(2, "乙", "t2")
    picked = anchor_kit.select_for_shot([a, b], [2, 1])
    assert [item.character_id for item in picked] == [2, 1]


# --------------------------------------------------------------------------- #
# 渲染：独立锚点块
# --------------------------------------------------------------------------- #


def test_render_block_contains_locked_section_and_not_do():
    anchor = anchor_kit.CharacterAnchor(
        character_id=1,
        name="天命人",
        immutable=("golden circlet", "brown fur"),
        identity=("the destined one",),
        mutable=("fervent",),
    )
    block = anchor_kit.render_block([anchor])
    assert anchor_kit.BLOCK_HEADER in block
    assert "golden circlet, brown fur" in block
    assert "the destined one" in block
    assert "fervent" in block
    assert "天命人" in anchor_kit.render_not_do([anchor])


def test_flat_anchors_fall_back_to_single_block():
    """只传扁平 anchors 的老调用方也走同一套锚点块，注入格式保持单一。"""
    text = anchor_kit.render_for_prompt((), ["golden circlet", "brown fur"])
    assert anchor_kit.BLOCK_HEADER in text
    assert "golden circlet, brown fur" in text


def test_structured_anchors_merge_project_extras():
    class Payload:
        character_id = 9
        name = "神秘身影"
        immutable = ["hooded cloak"]
        identity: list[str] = []
        mutable: list[str] = []

    text = anchor_kit.render_for_prompt([Payload()], ["Hooded  Cloak", "project extra"])
    assert "hooded cloak" in text
    assert "项目补充词：project extra" in text
    assert "Hooded  Cloak" not in text


def test_project_extras_survive_shot_filter_without_leaking_other_roles():
    class Payload:
        def __init__(self, cid, token, mutable):
            self.character_id = cid
            self.name = f"角色{cid}"
            self.immutable = [token]
            self.identity = []
            self.mutable = [mutable]

    payload = [Payload(1, "golden circlet", "fervent"), Payload(2, "hooded cloak", "sad")]
    flat = ["golden circlet", "fervent", "hooded cloak", "sad", "extra", "Extra"]
    text = anchor_kit.render_for_prompt(payload, flat, [1])
    assert "golden circlet" in text and "fervent" in text
    assert "hooded cloak" not in text and "sad" not in text
    assert text.count("extra") == 1
    empty = anchor_kit.render_for_prompt(payload, flat, [])
    assert "项目补充词：extra" in empty
    assert all(token not in empty for token in flat[:4])
    unbound = anchor_kit.render_for_prompt(payload, flat, [99])
    assert "项目补充词：extra" in unbound
    assert all(token not in unbound for token in flat[:4])


def test_project_extras_do_not_consume_character_limit():
    class Payload:
        def __init__(self, cid):
            self.character_id = cid
            self.name = f"角色{cid}"
            self.immutable = [f"token{cid}"]
            self.identity = []
            self.mutable = []

    payload = [Payload(i) for i in range(1, 6)]
    text = anchor_kit.render_for_prompt(payload, ["extra"])
    assert "项目补充词：extra" in text
    assert all(f"token{i}" in text for i in range(1, 5))
    assert "token5" not in text
    assert "项目补充词的固定外观" not in text


def test_truncated_character_tokens_are_not_promoted_to_extras():
    class Payload:
        character_id = 1
        name = "甲"
        immutable = [f"token{i}" for i in range(anchor_kit.MAX_IMMUTABLE + 1)]
        identity = []
        mutable = []

    text = anchor_kit.render_for_prompt([Payload()], [Payload.immutable[-1], "extra"], [])
    assert Payload.immutable[-1] not in text
    assert "extra" in text


def test_no_anchor_still_instructs_self_consistency():
    """完全没有锚点时也要给指令，否则模型每镜都会重新想象人物长相。"""
    text = anchor_kit.render_for_prompt((), [])
    assert "保持完全一致" in text


def test_render_for_prompt_applies_shot_binding():
    class Payload:
        def __init__(self, cid: int, name: str, token: str):
            self.character_id = cid
            self.name = name
            self.immutable = [token]
            self.identity: list[str] = []
            self.mutable: list[str] = []

    payload = [Payload(1, "天命人", "golden circlet"), Payload(2, "神秘身影", "hooded cloak")]
    text = anchor_kit.render_for_prompt(payload, [], [2])
    assert "hooded cloak" in text
    assert "golden circlet" not in text


# --------------------------------------------------------------------------- #
# 预设与锁级默认值
# --------------------------------------------------------------------------- #


def test_preset_tags_all_carry_english_token():
    missing = [item.name for item in presets.PRESET_TAGS if not item.prompt_token.strip()]
    assert missing == []


def test_preset_appearance_tags_are_immutable():
    for item in presets.PRESET_TAGS:
        if item.category == "appearance":
            assert item.lock == "immutable", item.name


def test_default_lock_by_category():
    assert presets.default_lock_level("appearance") == "immutable"
    assert presets.default_lock_level("character") == "identity"
    assert presets.default_lock_level("emotion") == "mutable"
    assert presets.default_lock_level("palette") == "style"
    assert presets.default_lock_level("lighting") == "style"
