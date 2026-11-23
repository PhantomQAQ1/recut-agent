"""提示词拼装与平台适配的测试。

覆盖四件事：
1. 六段结构（镜头 / 锚点 / 动作场景 / 运镜 / 画质）确实进了成品；
2. 锚点去重、已有锚点不重复前置；
3. 图生视频切换写法、超长裁剪顺序；
4. 接进 Agent 之后，卡片不再是「只有镜头提示词」。
"""

from __future__ import annotations

import asyncio

import prompt_builder
from prompt_builder import (
    PLATFORM_PROFILES,
    compose,
    ensure_anchors,
    is_thin,
    profile_for,
    split_bilingual,
)
from schemas import GenerateRequest, Shot, normalize_shot

FULL_CONTENT = "主角在现代室内空间工作，双手持续整理货架，柔和顶光，画面右侧构图"


def _shot(**overrides) -> Shot:
    raw = {
        "duration": "04s",
        "scale": "全景 WS",
        "lens": "28mm",
        "move": "固定机位 Static",
        "title": "主角工作",
        "description": FULL_CONTENT,
        "prompt": "",
        "runwayPrompt": "",
        "palette": "from-amber-950 via-orange-950 to-slate-950",
        "scene": "lantern",
    }
    raw.update(overrides)
    return Shot(**normalize_shot(raw, 0))


# --------------------------------------------------------------------------- #
# 拆解与平台画像
# --------------------------------------------------------------------------- #


def test_split_bilingual_keeps_both_halves():
    assert split_bilingual("特写 ECU") == ("特写", "ECU")
    assert split_bilingual("急速推镜 Crash Zoom") == ("急速推镜", "Crash Zoom")
    assert split_bilingual("中近景") == ("中近景", "")
    assert split_bilingual("") == ("", "")


def test_profile_resolves_model_names_and_defaults():
    assert profile_for("即梦 Jimeng").key == "jimeng"
    assert profile_for("Runway Gen-3").language == "en"
    assert profile_for("kling").key == "kling"
    # 未知模型不许崩，退回默认平台
    assert profile_for("不存在的模型").key == prompt_builder.DEFAULT_PLATFORM


# --------------------------------------------------------------------------- #
# 中文成品
# --------------------------------------------------------------------------- #


def test_compose_zh_carries_six_segments():
    composed = compose(
        size="特写 ECU",
        lens="85mm",
        move="急速推镜 Crash Zoom",
        content_zh=FULL_CONTENT,
        anchors=["golden circlet", "brown fur"],
        style="燃向踩点",
        platform="jimeng",
    )
    text = composed.zh
    assert text.startswith("golden circlet, brown fur")   # 锚点前置
    assert "85mm 特写" in text                              # 镜头
    assert "主角在现代室内空间工作" in text                  # 内容
    assert "急速推镜" in text                               # 运镜
    assert "强烈戏剧张力" in text                            # 画质（燃向踩点的影调）
    assert composed.dropped == []
    assert not composed.truncated


def test_compose_en_uses_acronyms_and_english_content():
    composed = compose(
        size="特写 ECU",
        lens="85mm",
        move="急速推镜 Crash Zoom",
        content_zh=FULL_CONTENT,
        content_en="a clerk sorting shelves in a modern interior, soft top light",
        anchors=["golden circlet"],
        style="燃向踩点",
        platform="runway",
    )
    assert "85mm ECU" in composed.en
    assert "Crash Zoom" in composed.en
    assert "sorting shelves" in composed.en
    assert "golden circlet" in composed.en


# --------------------------------------------------------------------------- #
# 锚点
# --------------------------------------------------------------------------- #


def test_anchor_already_present_is_not_duplicated():
    composed = compose(
        size="全景 WS",
        lens="28mm",
        move="固定机位 Static",
        content_zh="golden circlet 的战士站在戏台上",
        anchors=["golden circlet", "brown fur"],
        platform="jimeng",
    )
    assert composed.zh.count("golden circlet") == 1
    assert "brown fur" in composed.zh


def test_ensure_anchors_is_idempotent():
    once = ensure_anchors("战士站在戏台上", ["golden circlet"])
    twice = ensure_anchors(once, ["golden circlet"])
    assert once == "golden circlet，战士站在戏台上"
    assert twice == once


# --------------------------------------------------------------------------- #
# 图生视频 & 裁剪
# --------------------------------------------------------------------------- #


def test_reference_shot_switches_to_motion_wording():
    composed = compose(
        size="全景 WS",
        lens="28mm",
        move="缓慢横移 Truck",
        content_zh=FULL_CONTENT,
        anchors=["golden circlet"],
        style="燃向踩点",
        has_reference=True,
        platform="jimeng",
    )
    assert "保持首帧" in composed.zh
    assert "胶片颗粒" not in composed.zh      # 图生视频不叠画质词
    assert "缓慢横移" in composed.zh


def test_over_limit_drops_grade_before_truncating(monkeypatch):
    tight = prompt_builder.PlatformProfile(
        key="jimeng",
        label="即梦 Jimeng",
        language="zh",
        max_chars=70,
        anchor_position="prefix",
        supports_first_frame=True,
    )
    monkeypatch.setitem(PLATFORM_PROFILES, "jimeng", tight)

    composed = compose(
        size="全景 WS",
        lens="28mm",
        move="固定机位 Static",
        content_zh=FULL_CONTENT,
        anchors=["golden circlet"],
        style="燃向踩点",
        platform="jimeng",
    )
    assert len(composed.zh) <= 70
    assert "grade" in composed.dropped
    assert "golden circlet" in composed.zh    # 锚点永不丢


def test_duration_and_duplicate_camera_clause_are_cleaned():
    composed = compose(
        size="全景 WS",
        lens="28mm",
        move="固定机位 Static",
        content_zh="主角保持稳定动作，镜头固定3.5秒",
        platform="jimeng",
    )
    assert "3.5" not in composed.zh
    assert composed.zh.count("固定") == 1


# --------------------------------------------------------------------------- #
# 半成品判定与收敛
# --------------------------------------------------------------------------- #


def test_is_thin_detects_one_liner():
    assert is_thin("主角保持稳定动作，镜头固定3.5秒")
    assert is_thin("")
    assert not is_thin("85mm 特写：主角回头，急速推镜，胶片颗粒")


def test_apply_rebuilds_thin_shot_from_description():
    shot = _shot(prompt="主角保持稳定动作，镜头固定3.5秒", runwayPrompt="locked-off camera")
    fixed = prompt_builder.apply(
        shot, anchors=["golden circlet"], style="燃向踩点", platform="jimeng"
    )
    assert "28mm 全景" in fixed.prompt
    assert FULL_CONTENT in fixed.prompt
    assert "golden circlet" in fixed.prompt
    assert "3.5" not in fixed.prompt


def test_apply_keeps_complete_prompt_and_only_adds_anchors():
    complete = "85mm 特写：主角回头，急速推镜，胶片颗粒"
    shot = _shot(scale="特写 ECU", lens="85mm", prompt=complete, runwayPrompt="85mm ECU, push in")
    fixed = prompt_builder.apply(shot, anchors=["golden circlet"], platform="jimeng")
    assert fixed.prompt.startswith("golden circlet")
    assert complete in fixed.prompt


# --------------------------------------------------------------------------- #
# 接进 Agent 后的效果
# --------------------------------------------------------------------------- #


def test_agent_plan_prompt_is_no_longer_a_one_liner(monkeypatch):
    import forward_adapter

    class _NoKeySettings:
        llm_ready = False
        llm_api_key = None
        llm_base_url = "https://example.invalid/v1"
        llm_model = "stub-model"
        request_timeout = 5.0

    monkeypatch.setattr(forward_adapter, "settings", _NoKeySettings())

    plan, _ = asyncio.run(
        forward_adapter.agent_plan(
            GenerateRequest(
                idea="一个人在便利店发现收银员是未来的自己",
                style="搞笑反转",
                model="即梦 Jimeng",
                anchors=["golden circlet"],
            )
        )
    )
    first = plan.shots[0].agent_shot
    assert first is not None
    # 镜头语言、场景、锚点都要在成品里，而不是只留一句动作
    assert "全景" in first.prompt
    assert "35mm" in first.prompt          # 全景 WS 的默认焦段
    assert "室内" in first.prompt          # 来自首帧描述，而不是 video 字段
    assert "golden circlet" in first.prompt
    assert "秒" not in first.prompt        # 时长不该进提示词

