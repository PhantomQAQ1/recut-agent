"""H4：连续性账本的测试。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import continuity
import main
from schemas import ContinuityRequest, Shot, normalize_shot

PROMPT = "golden circlet，85mm 特写：战士在古戏台上回头，急速推镜，胶片颗粒，电影级光影"


def _shot(*, index: int = 0, scene: str = "lantern", **extra) -> Shot:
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
        "scene": scene,
    }
    shot = Shot(**normalize_shot(raw, index))
    return shot.model_copy(update=extra) if extra else shot


def _codes(ledger: dict) -> set[str]:
    return {item["code"] for item in ledger["conflicts"]}


def test_scene_thrash_and_missing_transition_are_reported():
    shots = [_shot(index=0), _shot(index=1, scene="curtain"), _shot(index=2)]
    ledger = continuity.build(shots)
    assert ledger["schema"] == continuity.LEDGER_SCHEMA
    assert ledger["summary"]["shots"] == 3
    assert ledger["entries"][0]["scene_label"] == "灯笼暖光"
    codes = _codes(ledger)
    assert {"SCENE_THRASH", "SCENE_SWITCH_WITHOUT_TRANSITION"} <= codes


def test_edit_note_suppresses_transition_conflict():
    shots = [
        _shot(index=0, edit="硬切"),
        _shot(index=1, scene="curtain", edit="推黑过渡"),
        _shot(index=2, edit="叠化"),
    ]
    ledger = continuity.build(shots)
    assert "SCENE_SWITCH_WITHOUT_TRANSITION" not in _codes(ledger)


def test_palette_flat_is_flagged():
    base = _shot(index=0)
    palette = base.palette
    shots = [_shot(index=index).model_copy(update={"palette": palette}) for index in range(4)]
    ledger = continuity.build(shots)
    assert "PALETTE_FLAT" in _codes(ledger)
    assert ledger["tracks"]["palettes"][0]["shots"] == [1, 2, 3, 4]


def test_character_tracks_carry_names():
    shots = [
        _shot(index=0, character_ids=[1, 2]),
        _shot(index=1, character_ids=[1]),
        _shot(index=2, character_ids=[1]),
        _shot(index=3, character_ids=[1]),
    ]
    ledger = continuity.build(shots, characters={1: "阿甲"})
    tracks = {track["id"]: track for track in ledger["tracks"]["characters"]}
    assert tracks[1]["name"] == "阿甲"
    assert tracks[1]["shots"] == [1, 2, 3, 4]
    assert tracks[2]["name"] == "角色 #2"


def test_one_off_character_is_reported():
    shots = [
        _shot(index=0, character_ids=[1]),
        _shot(index=1, character_ids=[1]),
        _shot(index=2, character_ids=[1]),
        _shot(index=3, character_ids=[1, 9]),
    ]
    ledger = continuity.build(shots)
    assert "CHARACTER_ONE_OFF" in _codes(ledger)


def test_markdown_lists_shots_and_conflicts():
    shots = [_shot(index=0), _shot(index=1, scene="curtain")]
    text = continuity.markdown(continuity.build(shots))
    assert "| 镜 |" in text
    assert "灯笼暖光" in text
    assert "SCENE_SWITCH_WITHOUT_TRANSITION" in text


def test_endpoint_returns_ledger_and_markdown():
    payload = ContinuityRequest(
        shots=[_shot(index=0, character_ids=[1]), _shot(index=1, scene="curtain")],
        characters=[{"id": 1, "name": "阿甲"}],
    )
    response = asyncio.run(main.continuity_storyboard(payload, user=SimpleNamespace(id=1)))
    assert response.status == "ok"
    assert response.schema_version == continuity.LEDGER_SCHEMA
    assert response.markdown.startswith("| 镜 |")
    assert response.ledger["entries"][0]["characters"][0]["name"] == "阿甲"
