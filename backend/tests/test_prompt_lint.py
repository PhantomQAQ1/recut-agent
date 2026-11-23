"""G3：提示词结构体检的测试。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import main
import prompt_lint
from prompt_builder import PLATFORM_PROFILES
from schemas import LintRequest, Shot, normalize_shot

COMPLETE = "golden circlet，85mm 特写：战士在古戏台上回头，急速推镜，胶片颗粒，电影级光影"


def _shot(prompt: str, **overrides) -> Shot:
    raw = {
        "duration": "04s",
        "scale": "特写 ECU",
        "lens": "85mm",
        "move": "急速推镜 Crash Zoom",
        "title": "战士回头",
        "description": "古戏台上，战士突然回头",
        "prompt": prompt,
        "runwayPrompt": prompt,
        "palette": "from-red-950 via-amber-950 to-slate-950",
        "scene": "sparks",
    }
    raw.update(overrides)
    return Shot(**normalize_shot(raw, 0))


def test_complete_prompt_passes():
    result = prompt_lint.lint_shot(_shot(COMPLETE), anchors=["golden circlet"], platform="jimeng")
    assert result["missing"] == []
    assert result["over_limit"] is False


def test_one_liner_is_flagged_for_structure():
    one_liner = "主角保持稳定动作，镜头固定3.5秒"
    result = prompt_lint.lint_shot(
        _shot(one_liner, scale="全景 WS", lens="35mm", move="固定机位 Static"),
        anchors=["golden circlet"],
        platform="jimeng",
    )
    # 没有焦段/景别、没有锚点、没有画质；运镜词也与卡片上的 move 不一致
    assert {"shot", "anchors", "move", "grade"} <= set(result["missing"])


def test_anchors_are_checked_against_bound_characters():
    result = prompt_lint.lint_shot(
        _shot(COMPLETE), anchors=["golden circlet", "brown fur"], platform="jimeng"
    )
    assert result["missing"] == ["anchors"]


def test_over_limit_reports_length(monkeypatch):
    tight = prompt_lint.profile_for("jimeng").__class__(
        key="jimeng",
        label="即梦 Jimeng",
        language="zh",
        max_chars=40,
        anchor_position="prefix",
        supports_first_frame=True,
    )
    monkeypatch.setitem(PLATFORM_PROFILES, "jimeng", tight)
    result = prompt_lint.lint_shot(_shot(COMPLETE), platform="jimeng")
    assert result["over_limit"] is True
    assert "length" in result["missing"]


def test_endpoint_returns_labels_and_summary():
    payload = LintRequest(
        shots=[
            _shot(COMPLETE),
            _shot("主角抬头", scale="全景 WS", lens="35mm", move="固定机位 Static"),
        ],
        anchors=["golden circlet"],
        platform="即梦 Jimeng",
    )
    response = asyncio.run(
        main.lint_storyboard(payload, user=SimpleNamespace(id=1))
    )
    assert response.summary.total == 2
    assert response.summary.missing_any == 1
    assert response.labels["anchors"] == "锚点"
    assert len(response.shots) == 2
