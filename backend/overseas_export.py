"""独立的海外创作素材包：只打包已保存的数据，不生成翻译或字幕。"""
from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from PIL import Image, UnidentifiedImageError

import assets_repo
import db
import repositories as repo
import uploads
from deps import require_user

router = APIRouter(prefix="/api/v1/projects", tags=["overseas-export"])

# 上限按 ZIP 中去重后的实际图片计，防止打包造成无界内存占用。
MAX_IMAGES = 100
MAX_IMAGE_TOTAL_BYTES = 100 * 1024 * 1024


def _image(user_id: int, image_id: object):
    if type(image_id) is not int or image_id <= 0:
        return None
    with db.connect() as conn:
        row = conn.execute("SELECT sha256, mime, bytes FROM uploads WHERE id = ? AND user_id = ?", (image_id, user_id)).fetchone()
    if not row:
        return None
    digest, mime, size = row["sha256"], row["mime"], row["bytes"]
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest) or mime not in uploads.ALLOWED or type(size) is not int or not 0 < size <= uploads.MAX_BYTES:
        return None
    path = uploads.upload_root() / (digest + uploads.ALLOWED[mime])
    try:
        if path.is_symlink() or not path.is_file():
            return None
        with path.open("rb") as stream:
            data = stream.read(uploads.MAX_BYTES + 1)
        if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
            return None
        with Image.open(io.BytesIO(data)) as image:
            if image.format != {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}.get(mime):
                return None
            image.verify()
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
        return None
    return data, uploads.ALLOWED[mime], mime, digest


def _ids(storyboard: dict, shots: list[dict]) -> set[int]:
    result = set()
    nodes = [storyboard, *shots]
    plan = storyboard.get("plan")
    if isinstance(plan, dict) and isinstance(plan.get("shots"), list):
        nodes.extend(item.get("agent_shot") for item in plan["shots"] if isinstance(item, dict))
    for node in nodes:
        if isinstance(node, dict) and isinstance(node.get("character_ids"), list):
            result.update(x for x in node["character_ids"] if type(x) is int and x > 0)
    return result


@router.get("/{project_id}/export/overseas")
def export_overseas(project_id: int, expected_version: int | None = None, user=Depends(require_user)) -> Response:
    project = repo.get_project(user.id, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    if expected_version is not None and project.version != expected_version:
        raise HTTPException(status_code=409, detail="项目已更新，请重新保存后导出")
    board = project.storyboard or {}
    shots = board.get("shots")
    if not isinstance(shots, list) or not shots or any(not isinstance(s, dict) for s in shots):
        raise HTTPException(status_code=422, detail="项目没有有效分镜")
    warnings = []
    manifest = {"schema": "recut.overseas-creative-pack/1", "project": {"id": project.id, "name": project.name, "version": project.version}, "shots": [], "characters": [], "subtitle": {"status": "not_provided", "path": None}, "images": [], "warnings": warnings}
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        saved_images = {}
        total_image_bytes = 0
        def add_image(image_id, context):
            nonlocal total_image_bytes
            result = _image(user.id, image_id)
            if result is None:
                warnings.append(f"{context}：参考图未提供、不可访问或已损坏。")
                return None
            data, suffix, mime, digest = result
            path = f"references/{image_id}{suffix}"
            if path not in saved_images:
                if len(saved_images) >= MAX_IMAGES or total_image_bytes + len(data) > MAX_IMAGE_TOTAL_BYTES:
                    raise HTTPException(status_code=413, detail="参考图数量或总字节数超过素材包上限，无法完整导出")
                archive.writestr(path, data)
                total_image_bytes += len(data)
                saved_images[path] = True
                manifest["images"].append({"path": path, "sha256": digest, "mime": mime})
            return path
        for i, shot in enumerate(shots, 1):
            zh = shot.get("prompt") if isinstance(shot.get("prompt"), str) else ""
            en = shot.get("runwayPrompt") if isinstance(shot.get("runwayPrompt"), str) else ""
            if not zh.strip(): warnings.append(f"SHOT {i:02d}：未提供中文提示词。")
            if not en.strip(): warnings.append(f"SHOT {i:02d}：未提供英文提示词。")
            ref = shot.get("reference_image_id")
            image_path = add_image(ref, f"SHOT {i:02d}") if ref is not None else None
            entry = {"number": i, "title": shot.get("title", ""), "duration": shot.get("duration", ""), "description": shot.get("description", ""), "scale": shot.get("scale", ""), "lens": shot.get("lens", ""), "move": shot.get("move", ""), "prompt_zh": zh, "prompt_en": en, "reference": image_path}
            # 缺失、null 和空列表语义不同，保留字段原貌而非补默认值。
            for key in ("character_ids", "platform_prompts", "platform_source"):
                if key in shot:
                    entry[key] = shot[key]
            manifest["shots"].append(entry)
        for character_id in sorted(_ids(board, shots)):
            character = assets_repo.get_character(user.id, character_id)
            if character is None:
                warnings.append(f"角色 {character_id}：不存在或不可访问。")
                continue
            with db.connect() as conn:
                refs = conn.execute("SELECT r.upload_id FROM character_references r JOIN uploads u ON u.id = r.upload_id WHERE r.character_id = ? AND u.user_id = ? ORDER BY r.created_at, r.upload_id", (character_id, user.id)).fetchall()
            paths = [p for row in refs if (p := add_image(row["upload_id"], f"角色 {character_id}"))]
            manifest["characters"].append({"id": character.id, "name": character.name, "role_label": character.role_label, "description": character.description, "prompt_anchor": character.prompt_anchor, "tags": [{"name": t.name, "prompt_token": t.prompt_token, "lock_level": t.lock_level} for t in character.tags], "references": paths})
        subtitle = board.get("subtitle_srt")
        if isinstance(subtitle, str) and subtitle.strip():
            archive.writestr("subtitles.srt", subtitle)
            manifest["subtitle"] = {"status": "provided", "path": "subtitles.srt"}
        else:
            warnings.append("未提供字幕；未生成或伪造字幕。")
        archive.writestr("shots.json", json.dumps(manifest["shots"], ensure_ascii=False, indent=2))
        archive.writestr("characters.json", json.dumps(manifest["characters"], ensure_ascii=False, indent=2))
        archive.writestr("warnings.txt", "\n".join(warnings) + "\n" if warnings else "无警告。\n")
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return Response(output.getvalue(), media_type="application/zip", headers={"Content-Disposition": "attachment; filename=\"creative-pack.zip\"; filename*=UTF-8''" + quote((project.name or "project") + "-creative-pack.zip", safe="")})
