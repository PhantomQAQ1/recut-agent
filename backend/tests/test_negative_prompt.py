"""H1：负向提示词拼装的测试。"""

from __future__ import annotations

import negative_prompt
from schemas import Shot, normalize_shot

PROMPT = "golden circlet，85mm 特写：战士在古戏台上回头，急速推镜，胶片颗粒，电影级光影"


def _shot(**overrides) -> Shot:
    raw = {
        "duration": "04s",
        "scale": "特写 ECU",
        "lens": "85mm",
        "move": "急速推镜 Crash Zoom",
        "title": "战士回头",
        "description": "古戏台上，战士突然回头",
        "prompt": PROMPT,
        "runwayPrompt": PROMPT,
        "palette": "from-red-950 via-amber-950 to-slate-950",
        "scene": "sparks",
    }
    raw.update({key: value for key, value in overrides.items() if key in raw})
    shot = Shot(**normalize_shot(raw, 0))
    extra = {key: value for key, value in overrides.items() if key not in raw}
    return shot.model_copy(update=extra) if extra else shot


def test_no_characters_skips_identity_block():
    negative = negative_prompt.compose(_shot())
    assert negative_prompt.IDENTITY not in negative.blocks
    assert "字幕" in negative.zh
    assert "改变人物固定外观" not in negative.zh


def test_bound_character_adds_identity_block():
    negative = negative_prompt.compose(_shot(character_ids=[1]))
    assert negative_prompt.IDENTITY in negative.blocks
    assert "改变人物固定外观" in negative.zh


def test_reference_adds_first_frame_guard():
    negative = negative_prompt.compose(_shot(reference_image_id=7))
    assert negative_prompt.REFERENCE in negative.blocks
    assert "偏离首帧" in negative.zh


def test_fixed_move_skips_composition_block():
    negative = negative_prompt.compose(_shot(move="固定机位 Static"))
    assert negative_prompt.COMPOSITION not in negative.blocks
    assert "构图混乱" not in negative.zh


def test_two_characters_add_cast_block():
    negative = negative_prompt.compose(_shot(character_ids=[1, 2]))
    assert negative_prompt.CAST in negative.blocks


def test_english_platform_gets_english_negative():
    text = negative_prompt.for_platform(_shot(character_ids=[1]), platform="runway")
    assert "changing a character's fixed appearance" in text
    assert "字幕" not in text


def test_attach_keeps_existing_text():
    shot = _shot(negativePrompt="已有负向词")
    assert negative_prompt.attach(shot).negativePrompt == "已有负向词"


def test_attach_fills_empty_field():
    shot = negative_prompt.attach(_shot())
    assert shot.negativePrompt.startswith("多余的手指")


def test_limits_truncate_from_the_tail():
    negative = negative_prompt.compose(_shot(character_ids=[1]), limit_zh=20)
    assert negative.truncated is True
    assert len(negative.zh) <= 20
    # 优先级最高的词组必须留下，被裁掉的只能是画风这类尾部内容。
    assert "改变人物固定外观" in negative.zh
    assert "3D 渲染" not in negative.zh


def test_append_to_uses_platform_language():
    assert "不要出现：" in negative_prompt.append_to("正向词", "多余的手指", platform="jimeng")
    assert "avoid: extra fingers" in negative_prompt.append_to("prompt", "extra fingers", platform="runway")
    assert negative_prompt.append_to("正向词", "") == "正向词"
