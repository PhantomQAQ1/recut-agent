"""工作区数据的导出 / 导入。

为什么需要它：数据库（`*.db`）和上传目录都在 `.gitignore` / `.dockerignore` 里，
不会随代码上传，所以本地和部署环境是两套完全独立的数据。
这条通道让用户能把本地的项目、角色、标签搬到另一个实例（反之亦然）。

v2 仅包含角色及故事板白名单引用的自有图片，附长度及 SHA-256；
每张最多 5 MiB、最多 100 张且合计最多 20 MiB，不含密码哈希。
旧 v2 包的图片若没有长度和摘要字段仍可导入；有字段时必须匹配。
"""

from __future__ import annotations

from typing import Any
from copy import deepcopy
import base64
import binascii
import hashlib

import uploads
import character_references

from fastapi import APIRouter, Depends
from pydantic import BaseModel

import assets_repo as assets
import db
import repositories as repo
from deps import require_user, verify_origin
from errors import AppError, ValidationRejected

router = APIRouter(
    prefix="/api/v1/data",
    tags=["data"],
    dependencies=[Depends(verify_origin)],
)

EXPORT_VERSION = 2
MAX_IMAGES = 100
MAX_IMAGE_TOTAL = 20 * 1024 * 1024


def _valid_image(data: bytes, mime: str) -> bool:
    try:
        uploads.validate_image(data, mime)
        return True
    except ValueError:
        return False


def _decode_images(items: Any) -> list[tuple[int, str, bytes]]:
    if not isinstance(items, list) or len(items) > MAX_IMAGES:
        raise ValidationRejected("图片列表无效或超过数量上限")
    result = []
    ids: set[int] = set()
    total = 0
    for item in items:
        if not isinstance(item, dict):
            raise ValidationRejected("图片格式无效")
        source, mime, encoded = item.get("source_id"), item.get("mime"), item.get("data")
        if type(source) is not int or source <= 0 or source in ids or not isinstance(encoded, str) or not isinstance(mime, str):
            raise ValidationRejected("图片来源 ID 或数据无效")
        if len(encoded) > ((uploads.MAX_BYTES + 2) // 3) * 4:
            raise ValidationRejected("图片超过大小上限")
        try:
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            raise ValidationRejected("图片编码无效")
        length, digest = item.get("bytes"), item.get("sha256")
        if ("bytes" in item and (type(length) is not int or length != len(data))) or ("sha256" in item and (not isinstance(digest, str) or digest != hashlib.sha256(data).hexdigest())):
            raise ValidationRejected("图片长度或 SHA-256 不匹配")
        total += len(data)
        if not data or len(data) > uploads.MAX_BYTES or total > MAX_IMAGE_TOTAL or not _valid_image(data, mime):
            raise ValidationRejected("图片格式无效或超过大小上限")
        ids.add(source)
        result.append((source, mime, data))
    return result


def _remap_storyboard(value: dict[str, Any], mapping: dict[int, int], image_mapping: dict[int, int] | None = None) -> tuple[dict[str, Any], int]:
    """Only rewrite known reference fields; never trust source database IDs."""
    result = deepcopy(value)
    unresolved = 0

    def rewrite(node: Any) -> None:
        nonlocal unresolved
        if not isinstance(node, dict):
            return
        ids = node.get("character_ids")
        if ids is not None and not isinstance(ids, list):
            node["character_ids"] = []
            unresolved += 1
        elif isinstance(ids, list):
            mapped = []
            for source in ids:
                if type(source) is int and source in mapping:
                    mapped.append(mapping[source])
                else:
                    unresolved += 1
            node["character_ids"] = mapped
        image = node.get("reference_image_id")
        if image is not None:
            target = (image_mapping or {}).get(image) if type(image) is int else None
            node["reference_image_id"] = target
            if target is None:
                unresolved += 1

    canvas = result.get("canvas")
    if isinstance(canvas, dict) and isinstance(canvas.get("nodes"), list):
        for node in canvas["nodes"]:
            if not isinstance(node, dict):
                continue
            character = node.get("characterId")
            if character is not None:
                target = mapping.get(character) if type(character) is int else None
                node["characterId"] = target
                if target is None:
                    unresolved += 1
            image = node.get("image")
            if image is not None:
                source = image.get("uploadId") if isinstance(image, dict) else None
                target = (image_mapping or {}).get(source) if type(source) is int else None
                if target is None:
                    node["image"] = None
                    unresolved += 1
                else:
                    image["uploadId"] = target
                    image["url"] = f"/api/v1/uploads/{target}"

    rewrite(result)
    for shot in result.get("shots", []) if isinstance(result.get("shots"), list) else []:
        rewrite(shot)
    plan = result.get("plan")
    if isinstance(plan, dict):
        for shot in plan.get("shots", []) if isinstance(plan.get("shots"), list) else []:
            if isinstance(shot, dict):
                rewrite(shot.get("agent_shot"))
    return result, unresolved


class ImportResult(BaseModel):
    created_projects: int
    created_characters: int
    created_tags: int
    skipped_projects: list[str] = []
    skipped_characters: list[str] = []
    unresolved_references: int = 0
    warnings: list[str] = []


def _character_payload(character: assets.Character) -> dict[str, Any]:
    return {
        "source_id": character.id,
        "name": character.name,
        "role_label": character.role_label,
        "description": character.description,
        "prompt_anchor": character.prompt_anchor,
        "tone": character.tone,
        "tags": [tag.name for tag in character.tags],
    }


@router.get("/export")
def export_data(user=Depends(require_user)) -> dict[str, Any]:
    """当前用户的全部项目、角色、标签。"""
    projects: list[dict[str, Any]] = []
    for summary in repo.list_projects(user.id):
        full = repo.get_project(user.id, int(summary["id"]))
        if full is None:
            raise ValidationRejected("项目读取失败，无法完整导出")
        projects.append({"name": full.name, "storyboard": full.storyboard})
    characters = assets.list_characters(user.id)
    with db.connect() as conn:
        references = conn.execute("SELECT r.character_id, r.upload_id FROM character_references r JOIN characters c ON c.id = r.character_id WHERE c.user_id = ? ORDER BY r.created_at, r.upload_id", (user.id,)).fetchall()
        image_ids = {int(r["upload_id"]) for r in references}
        for project in projects:
            storyboard = project["storyboard"]
            nodes = [storyboard]
            if isinstance(storyboard.get("shots"), list):
                nodes.extend(storyboard["shots"])
            plan = storyboard.get("plan")
            if isinstance(plan, dict) and isinstance(plan.get("shots"), list):
                nodes.extend(shot.get("agent_shot") for shot in plan["shots"] if isinstance(shot, dict))
            canvas = storyboard.get("canvas")
            if isinstance(canvas, dict) and isinstance(canvas.get("nodes"), list):
                for node in canvas["nodes"]:
                    if not isinstance(node, dict) or node.get("image") is None:
                        continue
                    image = node["image"]
                    image_id = image.get("uploadId") if isinstance(image, dict) else None
                    if type(image_id) is not int or image_id <= 0:
                        raise ValidationRejected("项目图片引用无效，无法完整导出")
                    image_ids.add(image_id)
            for node in nodes:
                if isinstance(node, dict) and node.get("reference_image_id") is not None:
                    image_id = node["reference_image_id"]
                    if type(image_id) is not int or image_id <= 0:
                        raise ValidationRejected("项目图片引用无效，无法完整导出")
                    image_ids.add(image_id)
        if len(image_ids) > MAX_IMAGES:
            raise ValidationRejected("图片超过迁移数量上限")
        rows = []
        for image_id in sorted(image_ids):
            row = conn.execute("SELECT * FROM uploads WHERE user_id = ? AND id = ?", (user.id, image_id)).fetchone()
            if row is None:
                raise ValidationRejected("引用图片不存在或不属于当前用户，无法完整导出")
            rows.append(row)
    if len(rows) > MAX_IMAGES or sum(row["bytes"] for row in rows) > MAX_IMAGE_TOTAL:
        raise ValidationRejected("图片超过迁移数量或总大小上限")
    images = []
    for row in rows:
        mime, digest = row["mime"], row["sha256"]
        if mime not in uploads.ALLOWED or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValidationRejected("图片元数据无效")
        path = uploads.upload_root() / f"{digest}{uploads.ALLOWED[mime]}"
        try:
            if path.is_symlink() or row["bytes"] <= 0 or row["bytes"] > uploads.MAX_BYTES:
                raise ValidationRejected("图片文件无效或超过大小上限")
            with path.open("rb") as stream:
                data = stream.read(uploads.MAX_BYTES + 1)
        except OSError:
            raise ValidationRejected("图片文件丢失，无法完整导出")
        if len(data) != row["bytes"] or hashlib.sha256(data).hexdigest() != digest or not _valid_image(data, mime):
            raise ValidationRejected("图片文件损坏或格式无效")
        images.append({"source_id": row["id"], "mime": mime, "bytes": len(data), "sha256": digest, "data": base64.b64encode(data).decode("ascii")})
    character_payloads = [_character_payload(item) for item in characters]
    for item in character_payloads:
        item["reference_image_ids"] = [r["upload_id"] for r in references if r["character_id"] == item["source_id"]]
    return {
        "version": EXPORT_VERSION,
        "images": images,
        "exported_at": db.now_iso(),
        "email": user.email,
        "projects": projects,
        "characters": character_payloads,
        "tags": [
            {"name": tag.name, "category": tag.category, "tone": tag.tone,
             "prompt_token": tag.prompt_token, "lock_level": tag.lock_level,
             "anchor_enabled": tag.anchor_enabled}
            for tag in assets.list_tags(user.id)
        ],
    }


@router.post("/import", response_model=ImportResult)
def import_data(payload: dict[str, Any], user=Depends(require_user)) -> ImportResult:
    """把导出的 JSON 合并进当前账号。

    同名项目/角色会跳过（不覆盖、不重复），返回里会列出被跳过的名字。
    """
    version = payload.get("version")
    if type(version) is not int or version not in (1, EXPORT_VERSION):
        raise ValidationRejected("不支持的数据版本，需要 version=1 或 2")

    tags_in = payload.get("tags") or []
    characters_in = payload.get("characters") or []
    projects_in = payload.get("projects") or []
    if not isinstance(tags_in, list) or not isinstance(characters_in, list) or not isinstance(projects_in, list):
        raise ValidationRejected("数据格式不正确")

    if version == 2:
        source_ids = [item.get("source_id") for item in characters_in if isinstance(item, dict)]
        if len(source_ids) != len(characters_in) or any(type(i) is not int or i <= 0 for i in source_ids) or len(set(source_ids)) != len(source_ids):
            raise ValidationRejected("角色 source_id 必须是唯一的正整数")

    decoded_images = _decode_images(payload.get("images", [])) if version == 2 else []
    if version == 2:
        for item in characters_in:
            refs = item.get("reference_image_ids", [])
            if not isinstance(refs, list) or len(refs) > character_references.MAX_REFERENCES or any(type(ref) is not int or ref <= 0 for ref in refs) or len(set(refs)) != len(refs):
                raise ValidationRejected("角色参考图列表无效")
    # One database write lock covers every imported row and file publication.
    # Only files created by this import are candidates for rollback cleanup.
    import json
    import os
    import presets

    created_files = []
    try:
        with db.transaction() as conn:
            image_mapping: dict[int, int] = {}
            for source, mime, data in decoded_images:
                digest = hashlib.sha256(data).hexdigest()
                try:
                    path, created = uploads.publish_image(data, mime)
                except ValueError as exc:
                    raise ValidationRejected("图片存储路径或文件无效") from exc
                if created:
                    created_files.append((path, digest, mime))
                row = conn.execute("SELECT id, mime, bytes FROM uploads WHERE user_id = ? AND sha256 = ?", (user.id, digest)).fetchone()
                if row is None:
                    width, height = uploads._image_size(data)
                    cursor = conn.execute("INSERT INTO uploads (user_id, sha256, mime, bytes, width, height, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)", (user.id, digest, mime, len(data), width, height, db.now_iso()))
                    image_mapping[source] = int(cursor.lastrowid)
                else:
                    if row["mime"] != mime or row["bytes"] != len(data):
                        raise ValidationRejected("图片存储元数据冲突")
                    image_mapping[source] = int(row["id"])

            tag_ids = {row["name_key"]: row["id"] for row in conn.execute("SELECT id, name_key FROM tags WHERE user_id = ?", (user.id,))}
            created_tags = 0
            warnings: list[str] = []
            for item in tags_in:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                if not name:
                    continue
                display = assets.clean_name(name)
                category = str(item.get("category") or "character")
                tone = str(item.get("tone") or "neutral")
                token = assets.clean_name(str(item.get("prompt_token") or ""))
                level = item.get("lock_level") or presets.default_lock_level(category)
                if not display or len(display) > 24 or category not in presets.TAG_CATEGORIES or tone not in presets.TAG_TONES or level not in presets.TAG_LOCK_LEVELS or len(token) > 120:
                    warnings.append(f"标签「{name}」无效，未导入。")
                    continue
                key = assets.normalize_key(display)
                if key not in tag_ids:
                    now = db.now_iso()
                    cursor = conn.execute("INSERT INTO tags (user_id, name, name_key, category, tone, prompt_token, lock_level, anchor_enabled, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (user.id, display, key, category, tone, token, level, int(item.get("anchor_enabled", True) is True), now, now))
                    tag_ids[key] = int(cursor.lastrowid)
                    created_tags += 1

            existing_characters = {row["name_key"] for row in conn.execute("SELECT name_key FROM characters WHERE user_id = ?", (user.id,))}
            created_characters = 0
            skipped_characters: list[str] = []
            character_mapping: dict[int, int] = {}
            for item in characters_in:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                if not name:
                    continue
                display = assets.clean_name(name)
                key = assets.normalize_key(display)
                if key in existing_characters:
                    skipped_characters.append(name)
                    continue
                raw_tags = item.get("tags") or []
                if not isinstance(raw_tags, list):
                    warnings.append(f"角色「{name}」的标签格式无效。")
                    raw_tags = []
                tag_names = [str(tag).strip() for tag in raw_tags]
                linked = {tag_ids[assets.normalize_key(tag)] for tag in tag_names if assets.normalize_key(tag) in tag_ids}
                for tag in tag_names:
                    if assets.normalize_key(tag) not in tag_ids:
                        warnings.append(f"角色「{name}」的标签「{tag}」未找到。")
                tone = str(item.get("tone") or "amber")
                if not display or len(display) > 40 or tone not in presets.TAG_TONES:
                    warnings.append(f"角色「{name}」无效，未导入。")
                    continue
                now = db.now_iso()
                cursor = conn.execute("INSERT INTO characters (user_id, name, name_key, role_label, description, consistency, prompt_anchor, tone, version, created_at, updated_at) VALUES (?, ?, ?, ?, ?, NULL, ?, ?, 1, ?, ?)", (user.id, display, key, assets.clean_name(str(item.get("role_label") or "")[:80]), str(item.get("description") or "")[:500].strip(), str(item.get("prompt_anchor") or "")[:500].strip(), tone, now, now))
                character_id = int(cursor.lastrowid)
                for tag_id in linked:
                    conn.execute("INSERT INTO character_tags (character_id, tag_id, created_at) VALUES (?, ?, ?)", (character_id, tag_id, now))
                existing_characters.add(key)
                if version == 2:
                    character_mapping[item["source_id"]] = character_id
                    for source in item.get("reference_image_ids", []):
                        target = image_mapping.get(source)
                        if target is None:
                            warnings.append(f"角色「{name}」的参考图未找到。")
                        else:
                            conn.execute("INSERT OR IGNORE INTO character_references (character_id, upload_id, created_at) VALUES (?, ?, ?)", (character_id, target, now))
                created_characters += 1

            existing_projects = {row["name"] for row in conn.execute("SELECT name FROM projects WHERE user_id = ?", (user.id,))}
            created_projects = 0
            unresolved_references = 0
            skipped_projects: list[str] = []
            for item in projects_in:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip() or "未命名项目"
                stored_name = name[:80]
                if stored_name in existing_projects:
                    skipped_projects.append(name)
                    continue
                storyboard = item.get("storyboard")
                if not isinstance(storyboard, dict):
                    storyboard = {}
                storyboard, unresolved = _remap_storyboard(storyboard, character_mapping, image_mapping)
                unresolved_references += unresolved
                repo._validate_character_references(conn, user.id, storyboard)
                now = db.now_iso()
                conn.execute("INSERT INTO projects (user_id, name, storyboard, created_at, updated_at) VALUES (?, ?, ?, ?, ?)", (user.id, stored_name, json.dumps(storyboard, ensure_ascii=False), now, now))
                existing_projects.add(stored_name)
                created_projects += 1

        return ImportResult(
            created_projects=created_projects, created_characters=created_characters,
            created_tags=created_tags, skipped_projects=skipped_projects,
            skipped_characters=skipped_characters, unresolved_references=unresolved_references,
            warnings=warnings + (["未映射的角色或图片引用已清除，请重新关联。"] if unresolved_references else []),
        )
    except BaseException:
        # Reacquire the writer lock after rollback (including commit failures). Never
        # remove an existing file or one now referenced by any user's upload row.
        if created_files:
            try:
                with db.transaction() as conn:
                    for path, digest, mime in created_files:
                        if conn.execute("SELECT 1 FROM uploads WHERE sha256 = ? AND mime = ? LIMIT 1", (digest, mime)).fetchone() is None:
                            try:
                                if not path.is_symlink():
                                    os.unlink(path)
                            except FileNotFoundError:
                                pass
            except Exception:
                # Cleanup failure must not hide the original import error.
                import logging
                logging.getLogger(__name__).exception("导入失败后清理图片失败")
        raise
