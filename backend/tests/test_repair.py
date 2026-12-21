"""H5：自动修复的测试。只覆盖确定性那条路，LLM 路径用假客户端验证"缺密钥就退化"。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import main
import repair
import storyboard
from errors import MissingConfigError
from schemas import RepairRequest, Shot, normalize_shot

ANCHOR = "golden circlet"
COMPLETE = f"{ANCHOR}，85mm 特写：战士在古戏台上回头，急速推镜，胶片颗粒，电影级光影"


def _shot(*, index: int = 0, prompt: str = COMPLETE, duration: str = "04s", **extra) -> Shot:
    raw = {
        "duration": duration,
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
    shot = Shot(**normalize_shot(raw, index))
    return shot.model_copy(update=extra) if extra else shot


def _payload(shots, *, strategy: str = "auto", rounds: int = 2) -> RepairRequest:
    return RepairRequest(shots=shots, anchors=[ANCHOR], strategy=strategy, rounds=rounds)


def test_auto_clamps_duration_and_fills_negative():
    # normalize_shot 会把时长夹到 3–6s，所以要绕过校验直接造一个越界值。
    shot = _shot().model_copy(update={"duration": "02s"})
    outcome = asyncio.run(repair.repair(_payload([shot])))
    actions = outcome.applied[0]["actions"]
    assert "DURATION_CLAMPED" in actions
    assert "NEGATIVE_ADDED" in actions
    assert outcome.shots[0].duration == "03s"
    assert outcome.shots[0].negativePrompt
    assert outcome.before["errors"] == 1
    assert outcome.after["errors"] == 0
    assert outcome.mode == "auto_only"
    assert outcome.llm_calls == 0


def test_thin_prompt_is_rebuilt_from_the_card():
    shot = _shot(prompt="主角抬头看向戏台", duration="04s", negativePrompt="多余的手指")
    outcome = asyncio.run(repair.repair(_payload([shot])))
    rebuilt = outcome.shots[0]
    assert "REBUILT" in outcome.applied[0]["actions"]
    assert len(rebuilt.prompt) > len("主角抬头看向戏台")
    assert ANCHOR in rebuilt.prompt
    assert "85mm" in rebuilt.prompt


def test_missing_anchors_are_prepended_without_rewriting():
    prompt = "85mm 特写：战士回头看向戏台，急速推镜，胶片颗粒，电影级光影"
    shot = _shot(prompt=prompt, negativePrompt="多余的手指")
    outcome = asyncio.run(repair.repair(_payload([shot])))
    repaired = outcome.shots[0]
    assert "ANCHORS_ADDED" in outcome.applied[0]["actions"]
    assert repaired.prompt.startswith(ANCHOR)
    assert repaired.prompt.endswith("电影级光影")


def test_bindings_survive_repair():
    shot = _shot(character_ids=[1, 2], reference_image_id=9).model_copy(update={"duration": "02s"})
    outcome = asyncio.run(repair.repair(_payload([shot])))
    repaired = outcome.shots[0]
    assert repaired.character_ids == [1, 2]
    assert repaired.reference_image_id == 9
    assert repaired.id == shot.id


def test_missing_key_degrades_to_auto_only(monkeypatch):
    async def boom(*_args, **_kwargs):
        raise MissingConfigError("缺少 DEEPSEEK_API_KEY")

    monkeypatch.setattr(storyboard, "refine_shot", boom)
    shots = [_shot(index=0), _shot(index=1)]
    outcome = asyncio.run(repair.repair(_payload(shots, strategy="llm")))
    assert outcome.mode == "auto_only"
    assert "未配置模型密钥" in outcome.note
    assert outcome.llm_calls == 0


def test_repair_endpoint_reports_before_and_after():
    payload = _payload([_shot().model_copy(update={"duration": "02s"})])
    response = asyncio.run(main.repair_storyboard(payload, user=SimpleNamespace(id=1)))
    assert response.status == "ok"
    assert response.before.errors == 1
    assert response.after.errors == 0
    assert response.shots[0].duration == "03s"
    assert response.shots[0].negativePrompt
    assert response.mode == "auto_only"
    assert response.applied[0].shot_id == 1
    assert "DURATION_CLAMPED" in response.applied[0].actions
