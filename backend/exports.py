"""导出：剪映草稿（实验性）。

重要说明
--------
剪映专业版的草稿格式**未公开、随版本变化**，这里生成的是最小可读结构：
每镜一张占位图（或用户上传的参考首帧）+ 一条文字轨写提示词。

它不保证能被任意版本导入。因此压缩包里同时附上 `shots.md` 与 `shots.csv`，
即使草稿导入失败，素材与文本清单依然可用。不要把这里当成稳定格式依赖。
"""

from __future__ import annotations

import csv
import io
import json
import re
import struct
import uuid
import zipfile
import zlib
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from PIL import Image, ImageOps, UnidentifiedImageError

import repositories as repo
from deps import require_user
from uploads import ALLOWED as UPLOAD_SUFFIXES
from uploads import upload_root

router = APIRouter(prefix="/api/v1/projects", tags=["exports"])

# 与前端 lib/palettes.ts 的起始色保持一致
PALETTE_RGB: dict[str, tuple[int, int, int]] = {
    "from-amber-950 via-orange-950 to-slate-950": (0x45, 0x1A, 0x03),
    "from-indigo-950 via-slate-900 to-amber-950": (0x1E, 0x1B, 0x4B),
    "from-red-950 via-amber-950 to-slate-950": (0x45, 0x0A, 0x0A),
    "from-teal-950 via-emerald-950 to-slate-950": (0x04, 0x2F, 0x2E),
    "from-violet-950 via-purple-950 to-slate-950": (0x2E, 0x10, 0x65),
    "from-stone-800 via-stone-950 to-slate-950": (0x29, 0x25, 0x24),
    "from-sky-950 via-slate-900 to-indigo-950": (0x08, 0x2F, 0x49),
    "from-rose-950 via-red-950 to-stone-950": (0x4C, 0x05, 0x19),
}

CANVAS_WIDTH = 1920
CANVAS_HEIGHT = 1080
FPS = 30


def solid_png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """生成纯色 PNG。不引 Pillow：zlib + struct 足够。"""
    row = b"\x00" + bytes(rgb) * width
    raw = row * height

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def _shot_seconds(duration: str) -> int:
    if not isinstance(duration, str) or not re.fullmatch(r"\d{2}s", duration):
        raise ValueError("时长必须是两位数字加 s，且大于零")
    seconds = int(duration[:2])
    if seconds <= 0:
        raise ValueError("时长必须大于零")
    return seconds


def _srt_time(milliseconds: int) -> str:
    hours, milliseconds = divmod(milliseconds, 3_600_000)
    minutes, milliseconds = divmod(milliseconds, 60_000)
    seconds, milliseconds = divmod(milliseconds, 1_000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{milliseconds:03d}"


def _shots_srt(shots: list[dict[str, Any]]) -> str:
    blocks = []
    cursor = 0
    for index, shot in enumerate(shots, 1):
        end = cursor + _shot_seconds(shot.get("duration")) * 1000
        text = str(shot.get("prompt") or shot.get("title") or f"SHOT {index:02d}").strip()
        blocks.append(f"{index}\n{_srt_time(cursor)} --> {_srt_time(end)}\n{text}")
        cursor = end
    return "\n\n".join(blocks) + "\n"


def _reference_png(data: bytes) -> tuple[bytes, int, int]:
    with Image.open(io.BytesIO(data)) as image:
        if image.format not in {"PNG", "JPEG", "WEBP"}:
            raise ValueError("不支持的图片格式")
        image.load()
        image = ImageOps.exif_transpose(image)
        width, height = image.size
        output = io.BytesIO()
        image.save(output, format="PNG")
        return output.getvalue(), width, height


def _palette_rgb(palette: str) -> tuple[int, int, int]:
    return PALETTE_RGB.get(palette, (0x24, 0x13, 0x0E))


def _shot_markdown(project_name: str, shots: list[dict[str, Any]]) -> str:
    lines = [f"# {project_name}", ""]
    for index, shot in enumerate(shots, start=1):
        lines.append(f"## SHOT {index:02d} · {shot.get('title', '')}")
        lines.append("")
        lines.append(
            f"- 时长：{shot.get('duration', '')} · 景别：{shot.get('scale', '')} · "
            f"焦段：{shot.get('lens', '')} · 运镜：{shot.get('move', '')}"
        )
        description = str(shot.get("description") or "").strip()
        if description:
            lines.append(f"- 画面：{description}")
        lines.append("")
        lines.append("**中文提示词**")
        lines.append("")
        lines.append("```")
        lines.append(str(shot.get("prompt") or ""))
        lines.append("```")
        lines.append("")
        lines.append("**英文提示词**")
        lines.append("")
        lines.append("```")
        lines.append(str(shot.get("runwayPrompt") or ""))
        lines.append("```")
        lines.append("")
    return "\n".join(lines)


CSV_COLUMNS = [
    "序号", "标题", "时长", "景别", "焦段", "运镜", "画面描述",
    "中文提示词", "英文提示词", "调色板", "场景",
]


def _csv_safe_cell(value: Any) -> str:
    text = str(value) if value is not None else ""
    # Spreadsheet apps may ignore leading whitespace before interpreting a formula.
    if text.startswith(("\t", "\r", "\n")) or re.match(r"^\s*[=+\-@]", text):
        return "'" + text
    return text


def _shots_csv(shots: list[dict[str, Any]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_COLUMNS)
    for index, shot in enumerate(shots, start=1):
        writer.writerow([_csv_safe_cell(value) for value in [
            index,
            shot.get("title", ""),
            shot.get("duration", ""),
            shot.get("scale", ""),
            shot.get("lens", ""),
            shot.get("move", ""),
            shot.get("description", ""),
            shot.get("prompt", ""),
            shot.get("runwayPrompt", ""),
            shot.get("palette", ""),
            shot.get("scene", ""),
        ]])
    return "\ufeff" + buffer.getvalue()  # BOM，Excel 直接打开不乱码


def _draft_content(project_name: str, shots: list[dict[str, Any]], draft_id: str | None = None, image_sizes: list[tuple[int, int]] | None = None) -> dict[str, Any]:
    """尽力构造剪映草稿结构。字段名参考社区逆向结果，不保证版本兼容。"""
    draft_id = draft_id or str(uuid.uuid4()).upper()
    video_materials: list[dict[str, Any]] = []
    text_materials: list[dict[str, Any]] = []
    video_segments: list[dict[str, Any]] = []
    text_segments: list[dict[str, Any]] = []

    cursor_us = 0
    for index, shot in enumerate(shots, start=1):
        seconds = _shot_seconds(shot.get("duration", "04s"))
        duration_us = seconds * 1_000_000
        image_name = f"shot-{index:02d}.png"
        material_id = str(uuid.uuid4()).upper()

        video_materials.append({
            "id": material_id,
            "type": "photo",
            "path": f"materials/{image_name}",
            "duration": duration_us,
            "width": image_sizes[index - 1][0] if image_sizes else 64,
            "height": image_sizes[index - 1][1] if image_sizes else 36,
            "material_name": image_name,
        })
        video_segments.append({
            "id": str(uuid.uuid4()).upper(),
            "material_id": material_id,
            "target_timerange": {"start": cursor_us, "duration": duration_us},
            "source_timerange": {"start": 0, "duration": duration_us},
        })

        text_id = str(uuid.uuid4()).upper()
        prompt = str(shot.get("prompt") or "").strip()
        text_materials.append({
            "id": text_id,
            "type": "text",
            "content": f"SHOT {index:02d}｜{shot.get('title', '')}\n{prompt}",
        })
        text_segments.append({
            "id": str(uuid.uuid4()).upper(),
            "material_id": text_id,
            "target_timerange": {"start": cursor_us, "duration": duration_us},
        })
        cursor_us += duration_us

    return {
        "id": draft_id,
        "name": project_name,
        "version": 360000,
        "fps": FPS,
        "canvas_config": {
            "width": CANVAS_WIDTH,
            "height": CANVAS_HEIGHT,
            "ratio": "16:9",
        },
        "duration": cursor_us,
        "materials": {"videos": video_materials, "texts": text_materials},
        "tracks": [
            {"type": "video", "segments": video_segments},
            {"type": "text", "segments": text_segments},
        ],
    }


def _draft_meta(project_name: str, draft_id: str, duration: int = 0) -> dict[str, Any]:
    return {
        "draft_id": draft_id,
        "draft_name": project_name,
        "draft_fold_path": "",
        "draft_root_path": "",
        "tm_duration": duration,
        "tm_draft_create": 0,
        "tm_draft_modified": 0,
    }


READ_ME = """ReCut Agent · 剪映草稿（实验性）
=====================================

这是一个「占位图 + 文字轨」的最小草稿：
- materials/shot-XX.png 是每镜的占位图（有参考首帧时用你的图）
- 文字轨按镜头顺序写入中文提示词

重要：剪映专业版的草稿格式未公开且随版本变化，本文件不保证能被任意版本导入。
如果导入失败，请直接使用同目录下的：
- shots.md   人读版分镜表（含中英提示词）
- shots.csv  表格版，可直接用 Excel 打开
- shots.srt  按镜头时间线生成的字幕
- warnings.txt  参考图缺失或无法读取时的提示

Windows 使用提示：先完整解压 ZIP；不要直接把 ZIP 当作草稿。
可备份已有草稿后，将 recut-draft 文件夹复制到当前剪映设置中显示的草稿目录，
再尝试在剪映中查看。实际目录、识别方式及是否支持取决于剪映版本；
此实验性结构和相对素材路径尚未经 Windows 剪映实测，可能无法识别或显示素材。
不要覆盖已有同名草稿；如无法识别，请使用上述素材、分镜表和字幕自行导入。
"""


@router.get("/{project_id}/export/jianying")
def export_jianying(project_id: int, expected_version: int | None = None, user=Depends(require_user)) -> Response:
    project = repo.get_project(user.id, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    if expected_version is not None and project.version != expected_version:
        raise HTTPException(status_code=409, detail="项目已更新，请重新保存后导出")

    storyboard = project.storyboard or {}
    shots = storyboard.get("shots") or []
    if not isinstance(shots, list) or not shots:
        raise HTTPException(status_code=422, detail="当前项目还没有镜头，无法导出")

    for index, shot in enumerate(shots, 1):
        if not isinstance(shot, dict):
            raise HTTPException(status_code=422, detail=f"第 {index} 镜格式无效")
        try:
            _shot_seconds(shot.get("duration"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"第 {index} 镜：{exc}") from exc

    project_name = project.name or "未命名项目"
    draft_id = str(uuid.uuid4()).upper()
    images: list[tuple[bytes, int, int]] = []
    warnings: list[str] = []
    for index, shot in enumerate(shots, 1):
        reference_id = shot.get("reference_image_id")
        image = None
        if reference_id is not None:
            data = _load_reference(user.id, reference_id) if type(reference_id) is int else None
            if data is not None:
                try:
                    image = _reference_png(data)
                except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
                    pass
            if image is None:
                warnings.append(f"SHOT {index:02d}：参考图片缺失、无权访问或格式无效，已使用占位图。")
        if image is None:
            image = (solid_png(64, 36, _palette_rgb(str(shot.get("palette") or ""))), 64, 36)
        images.append(image)

    content = _draft_content(project_name, shots, draft_id, [(w, h) for _, w, h in images])
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        root = "recut-draft"
        archive.writestr(f"{root}/draft_content.json", json.dumps(content, ensure_ascii=False, indent=2))
        archive.writestr(f"{root}/draft_meta_info.json", json.dumps(_draft_meta(project_name, draft_id, content["duration"]), ensure_ascii=False, indent=2))
        archive.writestr(f"{root}/README.txt", READ_ME)
        archive.writestr(f"{root}/shots.md", _shot_markdown(project_name, shots))
        archive.writestr(f"{root}/shots.csv", _shots_csv(shots))
        archive.writestr(f"{root}/shots.srt", _shots_srt(shots))
        archive.writestr(f"{root}/warnings.txt", "\n".join(warnings) + "\n" if warnings else "没有缺失的参考图片。\n")
        for index, (data, _, _) in enumerate(images, 1):
            archive.writestr(f"{root}/materials/shot-{index:02d}.png", data)

    filename = f"{project_name}-jianying-draft.zip"
    # HTTP 头只能放 latin-1，中文文件名必须用 RFC 5987 的 filename* 形式。
    disposition = (
        'attachment; filename="recut-draft.zip"; '
        f"filename*=UTF-8''{quote(filename)}"
    )
    return Response(
        content=buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": disposition},
    )


def _load_reference(user_id: int, upload_id: int) -> bytes | None:
    import db

    with db.connect() as conn:
        row = conn.execute(
            "SELECT sha256, mime FROM uploads WHERE id = ? AND user_id = ?",
            (upload_id, user_id),
        ).fetchone()
    if row is None:
        return None
    path = upload_root() / f"{row['sha256']}{UPLOAD_SUFFIXES.get(row['mime'], '')}"
    try:
        return path.read_bytes()
    except OSError:
        return None
