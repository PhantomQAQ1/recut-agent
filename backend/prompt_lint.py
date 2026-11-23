"""提示词结构体检：卡片上「缺哪一段」的判定。

只回答**结构全不全**，不评价文案好坏——后者需要语义判断，误报率高到没人看。
规则与 `prompt_builder` 共用同一套常量，避免"拼装觉得有、lint 觉得没有"。
"""

from __future__ import annotations

import re
from typing import Any, Sequence

from prompt_builder import (
    GENERAL_GRADE,
    STYLE_GRADE,
    _LENS,
    _SCALE_WORDS,
    profile_for,
    split_bilingual,
)

#: 段名 → 界面上的中文名。前端直接消费这个映射，不再自己维护一份。
SEGMENT_LABELS = {
    "shot": "镜头",
    "anchors": "锚点",
    "content": "画面",
    "move": "运镜",
    "grade": "画质",
    "length": "长度",
}

#: 画质词表：风格映射里的短语 + 通用词，命中任意一个就算有画质段。
_GRADE_WORDS: tuple[str, ...] = tuple(
    {
        word.strip()
        for pair in (*STYLE_GRADE.values(), GENERAL_GRADE)
        for phrase in pair
        for word in re.split(r"[，,、]", phrase)
        if len(word.strip()) >= 2
    }
) + ("胶片", "浅景深", "电影级", "cinematic", "film grain", "shallow depth")

_CONTENT_MIN = 12


def _norm(text: str) -> str:
    """匹配口径与 prompt_builder 一致：忽略空白与大小写。"""
    return re.sub(r"\s+", "", text or "").lower()


def _has_scale(text: str) -> bool:
    lowered = text.lower()
    return any(word.lower() in lowered for word in _SCALE_WORDS)


def _has_grade(text: str) -> bool:
    lowered = text.lower()
    return any(word.lower() in lowered for word in _GRADE_WORDS)


def lint_shot(
    shot,
    *,
    anchors: Sequence[str] = (),
    platform: str | None = None,
) -> dict[str, Any]:
    """体检单个镜头，返回缺失的段名与长度信息。"""
    profile = profile_for(platform)
    text = getattr(shot, "prompt", "") or ""
    normalized = _norm(text)
    missing: list[str] = []

    if not (_LENS.search(text) or _has_scale(text)):
        missing.append("shot")

    anchor_tokens = [token for token in anchors if (token or "").strip()]
    if any(_norm(token) not in normalized for token in anchor_tokens):
        missing.append("anchors")

    move_zh, move_en = split_bilingual(getattr(shot, "move", "") or "")
    if not any(part and _norm(part) in normalized for part in (move_zh, move_en)):
        missing.append("move")

    if not _has_grade(text):
        missing.append("grade")

    # 去掉锚点、镜头前缀、运镜词之后，剩下的才是「画面内容」
    body = text
    for part in (
        *anchor_tokens,
        getattr(shot, "lens", ""),
        getattr(shot, "scale", ""),
        move_zh,
        move_en,
    ):
        if part:
            body = body.replace(part, "")
    if len(body.strip(" ，,。；;.、")) < _CONTENT_MIN:
        missing.append("content")

    over_limit = len(text) > profile.max_chars
    if over_limit:
        missing.append("length")

    return {
        "shot_id": int(getattr(shot, "id", 0) or 0),
        "missing": missing,
        "chars": len(text),
        "limit": profile.max_chars,
        "over_limit": over_limit,
    }


def lint_shots(
    shots: Sequence[Any],
    *,
    anchors: Sequence[str] = (),
    platform: str | None = None,
) -> list[dict[str, Any]]:
    return [lint_shot(shot, anchors=anchors, platform=platform) for shot in shots]


def summarize(results: Sequence[dict[str, Any]]) -> dict[str, int]:
    return {
        "total": len(results),
        "missing_any": sum(1 for item in results if item["missing"]),
        "over_limit": sum(1 for item in results if item.get("over_limit")),
    }


def label_of(segment: str) -> str:
    return SEGMENT_LABELS.get(segment, segment)
