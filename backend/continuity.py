"""连续性账本：把「谁在第几镜、站在哪、什么色调」摊成一张可核对的表。

PenShot 里最值钱的不是生成能力，而是**把跨镜一致性当成账本问题**：
每面墙、每个道具、每个角色都有一条出场记录，冲突靠规则查，不靠模型自觉。

ReCut 的镜头卡已经有 ``scene`` / ``palette`` / ``character_ids`` / ``edit``，
足够直接做出第一版账本，不需要新表、不需要迁移：

- ``entries``   逐镜的事实快照（第几镜、什么景别、哪些角色、有没有首帧）
- ``tracks``    按维度归并的出场轨（场景/调色/角色），供前端画时间线
- ``conflicts`` 规则查出来的冲突，``severity`` 与 audit 共用同一套词汇

账本本身不进数据库：它由当前故事板**派生**，跟着 storyboard JSON 一起存也就一起走，
不需要为它增加迁移和失效逻辑。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence

LEDGER_SCHEMA = "recut.continuity/1"

SCENE_LABELS = {"lantern": "灯笼暖光", "curtain": "帷幕", "sparks": "火花"}

SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}

#: 少于这么多镜头的片子不做「角色只出现一次」这类统计，样本太小没有意义。
CHARACTER_TRACK_MIN_SHOTS = 4

#: 换场没有转场说明时，最多报这么多条，避免长片被刷屏。
MAX_TRANSITION_CONFLICTS = 4

#: 调色需要至少这么多镜才算「全片同调」。
PALETTE_FLAT_MIN_SHOTS = 4


@dataclass(frozen=True)
class Conflict:
    code: str
    severity: str
    message: str
    hint: str
    shot_ids: tuple[int, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "hint": self.hint,
            "shot_ids": list(self.shot_ids),
        }


def _scene_label(scene: str) -> str:
    return SCENE_LABELS.get(scene, scene or "未设定")


def _name(characters: Mapping[int, str] | None) -> Mapping[int, str]:
    return characters or {}


def _character_name(characters: Mapping[int, str] | None, character_id: int) -> str:
    label = _name(characters).get(character_id)
    return str(label).strip() if label else f"角色 #{character_id}"


def build(shots: Sequence, *, characters: Mapping[int, str] | None = None) -> dict[str, object]:
    """从镜头列表生成账本（纯函数，不读库、不联网）。"""

    entries: list[dict[str, object]] = []
    for shot in shots:
        character_ids = list(getattr(shot, "character_ids", None) or [])
        entries.append(
            {
                "shot_id": int(getattr(shot, "id", 0)),
                "scene": str(getattr(shot, "scene", "")),
                "scene_label": _scene_label(str(getattr(shot, "scene", ""))),
                "palette": str(getattr(shot, "palette", "")),
                "scale": str(getattr(shot, "scale", "")),
                "move": str(getattr(shot, "move", "")),
                "duration": str(getattr(shot, "duration", "")),
                "edit": str(getattr(shot, "edit", "") or "").strip(),
                "reference_image_id": getattr(shot, "reference_image_id", None),
                "characters": [
                    {"id": character_id, "name": _character_name(characters, character_id)}
                    for character_id in character_ids
                ],
            }
        )

    tracks = {
        "scenes": _runs(entries, "scene", "scene_label"),
        "palettes": _runs(entries, "palette", None),
        "characters": _character_tracks(entries, characters),
    }

    conflicts = _conflicts(entries)
    return {
        "schema": LEDGER_SCHEMA,
        "entries": entries,
        "tracks": tracks,
        "conflicts": [conflict.to_dict() for conflict in conflicts],
        "summary": {
            "shots": len(entries),
            "scenes": list(dict.fromkeys(entry["scene"] for entry in entries)),
            "characters": len(tracks["characters"]),
            "conflicts": {
                "error": sum(1 for item in conflicts if item.severity == "error"),
                "warning": sum(1 for item in conflicts if item.severity == "warning"),
                "info": sum(1 for item in conflicts if item.severity == "info"),
            },
        },
    }


def _runs(entries: Sequence[Mapping[str, object]], key: str, label_key: str | None) -> list[dict[str, object]]:
    """把相邻且同值的镜头压成一段，前端据此画场景/调色条。"""

    runs: list[dict[str, object]] = []
    for entry in entries:
        value = str(entry.get(key) or "")
        if runs and runs[-1]["value"] == value:
            runs[-1]["to"] = entry["shot_id"]
            runs[-1]["shots"].append(entry["shot_id"])
            continue
        run = {
            "value": value,
            "from": entry["shot_id"],
            "to": entry["shot_id"],
            "shots": [entry["shot_id"]],
        }
        if label_key:
            run["label"] = entry.get(label_key) or value
        runs.append(run)
    return runs


def _character_tracks(entries: Sequence[Mapping[str, object]], characters: Mapping[int, str] | None) -> list[dict[str, object]]:
    order: list[int] = []
    shots_by_id: dict[int, list[int]] = {}
    for entry in entries:
        for character in entry["characters"]:  # type: ignore[index]
            character_id = int(character["id"])  # type: ignore[index]
            if character_id not in shots_by_id:
                shots_by_id[character_id] = []
                order.append(character_id)
            shots_by_id[character_id].append(int(entry["shot_id"]))  # type: ignore[index]

    return [
        {
            "id": character_id,
            "name": _character_name(characters, character_id),
            "shots": shots_by_id[character_id],
        }
        for character_id in order
    ]


def _conflicts(entries: Sequence[Mapping[str, object]]) -> list[Conflict]:
    conflicts: list[Conflict] = []
    if not entries:
        return conflicts

    total = len(entries)

    # 账本条目里已经带了角色名，冲突消息直接用名字，避免前端再查一次。
    names: dict[int, str] = {}
    for entry in entries:
        for character in entry["characters"]:  # type: ignore[index]
            names.setdefault(int(character["id"]), str(character["name"]))  # type: ignore[index]

    # 1) 换场没有转场说明：前后两镜是不同的场景，但前一镜的 edit 是空的。
    switch_reports = 0
    for previous, current in zip(entries, entries[1:]):
        if previous["scene"] == current["scene"]:
            continue
        if str(previous.get("edit") or "").strip():
            continue
        if switch_reports >= MAX_TRANSITION_CONFLICTS:
            break
        switch_reports += 1
        conflicts.append(
            Conflict(
                code="SCENE_SWITCH_WITHOUT_TRANSITION",
                severity="warning",
                message=(
                    f"第 {previous['shot_id']} 镜「{previous['scene_label']}」切到"
                    f"第 {current['shot_id']} 镜「{current['scene_label']}」，但没有写转场"
                ),
                hint="在该镜的剪辑说明里补上转场（硬切/推黑/叠化），或在提示词里写清空间关系。",
                shot_ids=(int(previous["shot_id"]), int(current["shot_id"])),  # type: ignore[arg-type]
            )
        )

    # 2) 场景来回横跳：A → B → A，两次换场却没有镜头交代为什么回去。
    for index in range(len(entries) - 2):
        first, middle, last = entries[index], entries[index + 1], entries[index + 2]
        if first["scene"] == last["scene"] != middle["scene"] and not middle.get("edit"):
            conflicts.append(
                Conflict(
                    code="SCENE_THRASH",
                    severity="warning",
                    message=(
                        f"第 {first['shot_id']}、{middle['shot_id']}、{last['shot_id']} 镜在"
                        f"「{first['scene_label']}」和「{middle['scene_label']}」之间来回切换"
                    ),
                    hint="把中间那镜并进相邻场景，或补一个动作/视线把两次换场连起来。",
                    shot_ids=(int(first["shot_id"]), int(middle["shot_id"]), int(last["shot_id"])),  # type: ignore[arg-type]
                )
            )
            break

    # 3) 全片同调：四个镜头以上全是同一个 palette，片子会像一段素材切出来的。
    palettes = {str(entry["palette"]) for entry in entries}
    if total >= PALETTE_FLAT_MIN_SHOTS and len(palettes) == 1:
        conflicts.append(
            Conflict(
                code="PALETTE_FLAT",
                severity="warning",
                message=f"{total} 个镜头用的是同一套调色",
                hint="至少给情绪转折的那一镜换调色，观众才读得到段落变化。",
                shot_ids=tuple(int(entry["shot_id"]) for entry in entries),  # type: ignore[misc]
            )
        )

    # 4) 相邻两镜没有任何共同角色：可能是无意的穿帮，也可能是有意的平行剪辑。
    for previous, current in zip(entries, entries[1:]):
        prev_ids = {int(character["id"]) for character in previous["characters"]}  # type: ignore[index]
        curr_ids = {int(character["id"]) for character in current["characters"]}  # type: ignore[index]
        if prev_ids and curr_ids and not (prev_ids & curr_ids):
            conflicts.append(
                Conflict(
                    code="CAST_HANDOFF",
                    severity="info",
                    message=(
                        f"第 {previous['shot_id']} 镜与第 {current['shot_id']} 镜没有共同角色，"
                        "镜头之间没有交接点"
                    ),
                    hint="若不是有意的平行剪辑，给后一镜加一个前镜出现过的角色或道具。",
                    shot_ids=(int(previous["shot_id"]), int(current["shot_id"])),  # type: ignore[arg-type]
                )
            )
            break

    # 5) 角色只出现一次：先给 info，因为单人短片本来就可能是这样。
    if total >= CHARACTER_TRACK_MIN_SHOTS:
        counts: dict[int, int] = {}
        for entry in entries:
            for character in entry["characters"]:  # type: ignore[index]
                character_id = int(character["id"])  # type: ignore[index]
                counts[character_id] = counts.get(character_id, 0) + 1
        for character_id, count in counts.items():
            if count != 1:
                continue
            conflicts.append(
                Conflict(
                    code="CHARACTER_ONE_OFF",
                    severity="info",
                    message=f"「{names.get(character_id, f'角色 #{character_id}')}」全片只出现一镜",
                    hint="要么让它在别处露个脸，要么删掉绑定，避免观众记不住这个人。",
                )
            )

    return conflicts


def markdown(ledger: Mapping[str, object]) -> str:
    """把账本渲染成可以贴进文档/剧本会的表格。"""

    entries = list(ledger.get("entries") or [])
    lines = [
        "| 镜 | 场景 | 景别 | 运镜 | 时长 | 角色 | 调色 | 转场 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for entry in entries:
        names = "、".join(character["name"] for character in entry["characters"])  # type: ignore[index]
        palette = str(entry.get("palette") or "")
        # Tailwind 渐变类太长，表里只留最后一档色阶，够辨认就行。
        palette_short = palette.split()[-1].replace("to-", "") if palette else ""
        lines.append(
            "| {shot} | {scene} | {scale} | {move} | {duration} | {characters} | {palette} | {edit} |".format(
                shot=entry.get("shot_id"),
                scene=entry.get("scene_label"),
                scale=entry.get("scale"),
                move=entry.get("move"),
                duration=entry.get("duration"),
                characters=names or "—",
                palette=palette_short or "—",
                edit=entry.get("edit") or "—",
            )
        )

    conflicts = list(ledger.get("conflicts") or [])
    if conflicts:
        lines.append("")
        lines.append("**连续性冲突**")
        lines.append("")
        for conflict in conflicts:
            # 带上规则码：贴进剧本会或 issue 时，能直接对上 audit 里的同一条规则。
            lines.append(
                f"- `{conflict['code']}` [{conflict['severity']}] "
                f"{conflict['message']} —— {conflict['hint']}"
            )
    return "\n".join(lines)
