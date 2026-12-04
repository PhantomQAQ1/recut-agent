"""适配层测试：运镜映射与 Mock 计划契约。"""

from __future__ import annotations

import asyncio

from forward_adapter import _move, agent_plan
import forward_adapter
from llm import extract_json_object as _extract_json
from schemas import GenerateRequest

FRONTEND_MOVES = {
    "固定机位 Static",
    "缓慢横移 Truck",
    "手持跟拍 Handheld",
    "环绕跟拍 Orbit",
    "急速推镜 Crash Zoom",
    "低机位升格 Low angle",
    "缓慢拉远 Pull out",
    "横向摇镜 Pan",
    "升降机位 Crane",
}


def test_move_mapping_targets_frontend_options():
    assert _move("推") == "急速推镜 Crash Zoom"
    assert _move("固定") == "固定机位 Static"
    assert _move("拉") == "缓慢拉远 Pull out"
    # 未知值原样保留，不能被吞掉
    assert _move("滑轨") == "滑轨"
    assert _move(None) == "固定机位 Static"


def test_extract_json_handles_wrapped_output():
    """模型把 JSON 包在解释文字或代码块里时，也要能取出来。"""
    assert _extract_json('{"a": 1}') == {"a": 1}
    assert _extract_json('好的，结果如下：\n{"a": 2}\n希望有帮助') == {"a": 2}
    assert _extract_json('```json\n{"a": 3}\n```') == {"a": 3}
    # 嵌套对象不能被提前截断
    assert _extract_json('前言 {"a": {"b": 1}} 后记') == {"a": {"b": 1}}
    # 字符串里的大括号不能干扰配对
    assert _extract_json('{"a": "}"}') == {"a": "}"}


def test_agent_plan_without_key_is_marked_demo(monkeypatch):
    """没有模型 Key 时应走包内 Mock，并把"演示数据"标出来。

    用桩替换模块级 settings，避免测试结果依赖本地 .env 里到底有没有真实 Key。
    """

    class _NoKeySettings:
        llm_ready = False
        llm_api_key = None
        llm_base_url = "https://example.invalid/v1"
        llm_model = "stub-model"
        request_timeout = 5.0

    monkeypatch.setattr(forward_adapter, "settings", _NoKeySettings())

    plan, demo = asyncio.run(
        agent_plan(
            GenerateRequest(
                idea="一个人在便利店发现收银员是未来的自己",
                style="搞笑反转",
                model="可灵 Kling",
            )
        )
    )
    assert demo is True
    assert plan.shots
    assert "演示数据" in plan.narrative
    assert all(item.agent_shot is not None for item in plan.shots)
    assert all(item.move in FRONTEND_MOVES for item in plan.shots)
    # 展开时用的卡片必须与计划索引一一对应
    assert [item.index for item in plan.shots] == list(range(1, len(plan.shots) + 1))
    assert all(item.agent_shot.id == item.index for item in plan.shots)


def test_agent_plan_keeps_structured_character_and_project_extra(monkeypatch):
    class NoKey:
        llm_ready = False
        llm_api_key = None
        llm_base_url = 'https://example.invalid/v1'
        llm_model = 'stub-model'
        request_timeout = 5.0

    monkeypatch.setattr(forward_adapter, 'settings', NoKey())
    plan, _ = asyncio.run(agent_plan(GenerateRequest(
        idea='一个人在便利店发现收银员是未来的自己', style='搞笑反转', model='可灵 Kling',
        anchors=['golden circlet', 'TASK_MARKER'],
        character_anchors=[{'character_id': 1, 'name': '主角', 'immutable': ['golden circlet']}],
    )))
    for item in plan.shots:
        shot = item.agent_shot
        assert shot is not None
        assert 'golden circlet' in shot.prompt and 'TASK_MARKER' in shot.prompt
        assert 'golden circlet' in shot.runwayPrompt and 'TASK_MARKER' in shot.runwayPrompt
        for text in shot.platform_prompts.values():
            assert 'TASK_MARKER' in text
