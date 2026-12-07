from types import SimpleNamespace
import asyncio
import json

import pytest
from fastapi import HTTPException

import main
from schemas import ExpandShotRequest
from tests.mock_llm import Handler


BASE = {"id": 1, "duration": "04s", "scale": "全景 WS", "lens": "28mm", "move": "固定机位 Static", "title": "标题", "description": "夜雨，奔跑", "prompt": "28mm 全景 夜雨，奔跑，固定机位", "runwayPrompt": "28mm WS, running, Static", "palette": "from-sky-950 via-slate-900 to-indigo-950", "scene": "lantern", "platform_prompts": {"jimeng": "旧版"}, "platform_source": "旧标准"}


def payload(**updates):
    planned = {"index": 1, "duration": "04s", "scale": "全景 WS", "lens": "28mm", "move": "固定机位 Static", "purpose": "奔跑", "agent_shot": BASE}
    planned["original_plan"] = {key: planned[key] for key in ("duration", "scale", "lens", "move", "purpose")}
    planned.update(updates)
    return ExpandShotRequest(idea="夜雨", plan={"total_seconds": 4, "shots": [planned]}, index=1)


def test_edited_parameters_regenerate_and_invalidate_variants(monkeypatch):
    from schemas import Shot
    monkeypatch.setattr(type(main.settings), "llm_ready", property(lambda self: True))
    async def regenerate(req):
        assert req.plan.shots[0].purpose == "聚焦眼睛"
        return Shot(**{**BASE, "prompt": "85mm 特写 眼睛", "runwayPrompt": "85mm ECU eye"})
    monkeypatch.setattr(main.storyboard, "expand_shot", regenerate)
    req = payload(scale="特写 ECU", lens="85mm", move="急速推镜 Crash Zoom", purpose="聚焦眼睛")
    shot = asyncio.run(main.expand_storyboard_shot(req, user=SimpleNamespace(id=1))).shot
    assert shot.scale == "特写 ECU" and shot.lens == "85mm"
    assert BASE["prompt"] not in shot.prompt and BASE["runwayPrompt"] not in shot.runwayPrompt
    assert req.plan.shots[0].agent_shot.prompt == BASE["prompt"]
    assert shot.platform_prompts == {} and shot.platform_source == ""


def test_missing_credentials_returns_actionable_error(monkeypatch):
    monkeypatch.setattr(type(main.settings), "llm_ready", property(lambda self: False))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main.expand_storyboard_shot(payload(purpose=""), user=SimpleNamespace(id=1)))
    assert exc.value.status_code == 422 and "配置模型" in exc.value.detail


def test_unchanged_plan_preserves_variants():
    shot = asyncio.run(main.expand_storyboard_shot(payload(), user=SimpleNamespace(id=1))).shot
    assert shot.prompt == BASE["prompt"] and shot.platform_prompts == BASE["platform_prompts"]


def test_legacy_snapshot_missing_requires_model(monkeypatch):
    monkeypatch.setattr(type(main.settings), "llm_ready", property(lambda self: False))
    req = payload(original_plan=None)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main.expand_storyboard_shot(req, user=SimpleNamespace(id=1)))
    assert exc.value.status_code == 422
    assert req.plan.shots[0].agent_shot.prompt == BASE["prompt"]


def test_expand_prompt_contains_selected_purpose():
    import storyboard
    prompt = storyboard.build_expand_prompt(payload(purpose="聚焦眼睛"))
    assert "镜头目的：聚焦眼睛" in prompt
    assert BASE["prompt"] not in prompt and BASE["runwayPrompt"] not in prompt


def test_unknown_index_is_rejected_without_model_call():
    req = payload().model_copy(update={"index": 99})
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main.expand_storyboard_shot(req, user=SimpleNamespace(id=1)))
    assert exc.value.status_code == 422


def test_mock_forward_agent_protocol():
    def call(stage, data):
        return Handler._pick_response(json.dumps({"messages": [{"role": "system", "content": f"[STAGE:{stage}]"}, {"role": "user", "content": json.dumps(data)}]}))
    assert call("screenwriter", {})["beats"]
    cards = call("director", {})["cards"]
    assert cards and cards[0]["shot_size"]
    assert call("adapter", {"platform": "jimeng", "cards": cards})["cards"][0]["index"] == 0
    result = call("adapter-multi", {"platforms": ["runway"], "cards": [{"index": 7, "prompt": "test"}]})
    assert result["cards"][0]["prompts"]["runway"]
