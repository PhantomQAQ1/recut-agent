"""G2：三家平台版提示词（后台补齐）的测试。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import main
import prompt_builder
from schemas import PlatformFillRequest, Shot, normalize_shot


def _shot(shot_id: int = 1, *, prompt: str = "85mm 特写：战士回头，急速推镜，胶片颗粒") -> Shot:
    return Shot(
        **normalize_shot(
            {
                "duration": "04s",
                "scale": "特写 ECU",
                "lens": "85mm",
                "move": "急速推镜 Crash Zoom",
                "title": "战士回头",
                "description": "古戏台上，战士突然回头",
                "prompt": prompt,
                "runwayPrompt": "85mm ECU, the warrior turns back, crash zoom",
                "palette": "from-red-950 via-amber-950 to-slate-950",
                "scene": "sparks",
            },
            0,
        )
    ).model_copy(update={"id": shot_id})


class _FakeAgent:
    def __init__(self, mapping):
        self.mapping = mapping
        self.calls = []

    async def adapt_platforms(self, items, platforms):
        self.calls.append((len(items), list(platforms)))
        return self.mapping


def test_fill_adds_anchors_and_respects_platform_limit(monkeypatch):
    fake = _FakeAgent(
        {
            1: {
                "kling": "战士在古戏台上回头，镜头快速推近",
                "runway": "a warrior turns back on an opera stage, crash zoom in",
            }
        }
    )
    monkeypatch.setattr(main.forward_adapter, "build_agent", lambda: fake)
    monkeypatch.setattr(main, "settings", SimpleNamespace(llm_ready=True))

    payload = PlatformFillRequest(
        shots=[_shot(1)],
        platforms=["kling", "runway"],
        style="燃向踩点",
        anchors=["golden circlet"],
    )
    response = asyncio.run(main.fill_platform_prompts(payload, user=SimpleNamespace(id=1)))

    assert response.warning is None
    assert len(response.variants) == 1
    # 前端靠 source 判断能否合并到某张卡片，必须回显标准提示词
    assert response.variants[0].source == payload.shots[0].prompt
    variant = response.variants[0].platform_prompts
    assert set(variant) == {"kling", "runway"}
    # 平台版必须补上固定外观
    assert variant["kling"].startswith("golden circlet")
    assert "golden circlet" in variant["runway"]
    # 长度受该平台上限约束
    assert len(variant["kling"]) <= prompt_builder.PLATFORM_PROFILES["kling"].max_chars


def test_fill_filters_unknown_platforms(monkeypatch):
    fake = _FakeAgent({1: {"kling": "中文版"}})
    monkeypatch.setattr(main.forward_adapter, "build_agent", lambda: fake)
    monkeypatch.setattr(main, "settings", SimpleNamespace(llm_ready=True))

    payload = PlatformFillRequest(
        shots=[_shot(1)], platforms=["kling", "sora"], anchors=[]
    )
    asyncio.run(main.fill_platform_prompts(payload, user=SimpleNamespace(id=1)))
    assert fake.calls == [(1, ["kling"])]


def test_fill_without_key_returns_warning(monkeypatch):
    monkeypatch.setattr(main, "settings", SimpleNamespace(llm_ready=False))
    payload = PlatformFillRequest(shots=[_shot(1)], platforms=["kling"])
    response = asyncio.run(main.fill_platform_prompts(payload, user=SimpleNamespace(id=1)))
    assert response.variants == []
    assert response.warning and "未配置" in response.warning


def test_fill_swallows_upstream_failure(monkeypatch):
    class _Boom:
        async def adapt_platforms(self, items, platforms):
            raise RuntimeError("upstream 502")

    monkeypatch.setattr(main.forward_adapter, "build_agent", lambda: _Boom())
    monkeypatch.setattr(main, "settings", SimpleNamespace(llm_ready=True))

    payload = PlatformFillRequest(shots=[_shot(1)], platforms=["kling"])
    response = asyncio.run(main.fill_platform_prompts(payload, user=SimpleNamespace(id=1)))
    assert response.variants == []
    assert response.warning and "502" in response.warning


def test_agent_plan_keeps_current_platform_variant(monkeypatch):
    """a3 已经算出来的当前平台版本不再被丢弃。"""
    import forward_adapter
    from schemas import GenerateRequest

    class _NoKey:
        llm_ready = False
        llm_api_key = None
        llm_base_url = "https://example.invalid/v1"
        llm_model = "stub"
        request_timeout = 5.0

    monkeypatch.setattr(forward_adapter, "settings", _NoKey())
    plan, _ = asyncio.run(
        forward_adapter.agent_plan(
            GenerateRequest(
                idea="一个人在便利店发现收银员是未来的自己",
                style="搞笑反转",
                model="可灵 Kling",
                anchors=["golden circlet"],
            )
        )
    )
    first = plan.shots[0].agent_shot
    assert first is not None
    assert "kling" in first.platform_prompts
    # 过期判断依赖它：平台版是基于这一版标准提示词生成的
    assert first.platform_source == first.prompt
