"""H2/H3：分镜体检的测试。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import audit
import main
from schemas import AuditRequest, PlannedShot, Shot, ShotPlan, normalize_shot

ANCHOR = "golden circlet"


def _prompt(scale_cn: str, lens: str, move_cn: str, body: str) -> str:
    return f"{ANCHOR}，{lens} {scale_cn}：{body}，{move_cn}，胶片颗粒，电影级光影"


def _shot(
    *,
    prompt: str,
    index: int = 0,
    scale: str = "特写 ECU",
    lens: str = "85mm",
    move: str = "急速推镜 Crash Zoom",
    duration: str = "04s",
    **extra,
) -> Shot:
    raw = {
        "duration": duration,
        "scale": scale,
        "lens": lens,
        "move": move,
        "title": "战士回头",
        "description": "古戏台上，战士突然回头",
        "prompt": prompt,
        "runwayPrompt": prompt,
        "palette": "from-red-950 via-amber-950 to-slate-950",
        "scene": "sparks",
    }
    shot = Shot(**normalize_shot(raw, index))
    return shot.model_copy(update=extra) if extra else shot


def _film() -> list[Shot]:
    """一条体检应该满分的四镜片子：景别、运镜、场景都在变，锚点齐、有负向词。"""

    shots = [
        _shot(
            index=0,
            prompt=_prompt("全景", "35mm", "横向摇镜", "古戏台空旷，尘埃在光柱里缓慢漂浮，远处锣架泛着暗光"),
            scale="全景 WS",
            lens="35mm",
            move="横向摇镜 Pan",
            character_ids=[1],
            reference_image_id=11,
            negativePrompt="多余的手指",
        ),
        _shot(
            index=1,
            prompt=_prompt("中景", "50mm", "缓慢拉远", "战士停步回头，肩甲反光在帷幕上一闪而过"),
            scale="中景 MS",
            lens="50mm",
            move="缓慢拉远 Pull out",
            character_ids=[1],
            negativePrompt="多余的手指",
        ),
        _shot(
            index=2,
            prompt=_prompt("近景", "85mm", "急速推镜", "眼神从松弛转为警觉，瞳孔里映出戏台的暖金余晖"),
            scale="近景 CU",
            lens="85mm",
            move="急速推镜 Crash Zoom",
            character_ids=[1],
            negativePrompt="多余的手指",
        ),
        _shot(
            index=3,
            prompt=_prompt("特写", "85mm", "固定机位", "铁棍尖端缓缓抬起，火星顺着金属边缘滚落"),
            move="固定机位 Static",
            negativePrompt="多余的手指",
        ),
    ]
    return shots


def test_clean_film_scores_full_marks():
    report = audit.audit_shots(_film(), anchors=[ANCHOR], platform="jimeng")
    assert report.codes() == set()
    assert report.score == 100
    assert report.blocked is False


def test_missing_anchor_is_blocking_error():
    shots = _film()
    shots[0] = shots[0].model_copy(update={"prompt": "35mm 全景：古戏台空旷，尘埃漂浮，横向摇镜，胶片颗粒，电影级光影"})
    report = audit.audit_shots(shots, anchors=[ANCHOR], platform="jimeng")
    assert "SEGMENT_ANCHORS" in report.codes()
    assert report.blocked is True
    assert any(issue.shot_id == 1 for issue in report.issues if issue.code == "SEGMENT_ANCHORS")


def test_duration_out_of_range_is_auto_fixable():
    shots = _film()
    shots[0] = shots[0].model_copy(update={"duration": "02s"})
    report = audit.audit_shots(shots, anchors=[ANCHOR], platform="jimeng")
    duration_issue = next(issue for issue in report.issues if issue.code == "DURATION_RANGE")
    assert duration_issue.severity == "error"
    assert duration_issue.fix == "auto"
    assert duration_issue.shot_id == 1


def test_duplicate_prompt_is_flagged():
    shots = _film()
    shots[1] = shots[1].model_copy(update={"prompt": shots[0].prompt})
    report = audit.audit_shots(shots, anchors=[ANCHOR], platform="jimeng")
    assert "DUPLICATE_PROMPT" in report.codes()


def test_repeated_scale_and_missing_establishing_shot():
    body = "战士在古戏台上回头，瞳孔映出暖金色余晖"
    shots = [
        _shot(
            index=index,
            prompt=_prompt("特写", "85mm", "急速推镜", f"{body}{index}"),
            negativePrompt="多余的手指",
        )
        for index in range(4)
    ]
    report = audit.audit_shots(shots, anchors=[ANCHOR], platform="jimeng")
    codes = report.codes()
    assert "SCALE_MONOTONY" in codes
    assert "ESTABLISHING_MISSING" in codes


def test_missing_negative_prompt_is_informational():
    shots = _film()
    shots[0] = shots[0].model_copy(update={"negativePrompt": ""})
    report = audit.audit_shots(shots, anchors=[ANCHOR], platform="jimeng")
    issue = next(item for item in report.issues if item.code == "NEGATIVE_MISSING")
    assert issue.severity == "info"
    assert issue.fix == "auto"


def test_plan_audit_only_checks_story_shape():
    plan = ShotPlan(
        total_seconds=12,
        shots=[
            PlannedShot(index=1, duration="06s", scale="全景 WS", lens="35mm", move="固定机位 Static"),
            PlannedShot(index=2, duration="06s", scale="特写 ECU", lens="85mm", move="急速推镜 Crash Zoom"),
        ],
    )
    report = audit.audit_plan(plan, platform="jimeng")
    assert report.codes() == {"SHOT_COUNT_LOW"}
    assert report.blocked is False


def test_rules_endpoint_lists_known_codes():
    payload = main.storyboard_rules(user=SimpleNamespace(id=1))
    codes = {rule["code"] for rule in payload["rules"]}
    assert {"DURATION_RANGE", "SEGMENT_ANCHORS", "NEGATIVE_MISSING"} <= codes
    assert payload["severity_labels"]["error"] == "必须处理"


def test_audit_endpoint_returns_sorted_issues():
    payload = AuditRequest(shots=_film(), anchors=[ANCHOR], platform="即梦 Jimeng")
    response = asyncio.run(main.audit_storyboard(payload, user=SimpleNamespace(id=1)))
    assert response.score == 100
    assert response.blocked is False
    assert response.issues == []
    assert response.fix_labels["auto"] == "可自动修复"
