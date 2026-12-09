"""角色与标签的数据访问。

约定：
- 所有函数都以 `user_id` 过滤，别人的资产既查不到也改不了。
- 多语句改写一律放在 `db.transaction()` 里，整体成功或整体回滚。
- 任何改动都会递增 `characters.version`，让别的窗口的旧副本失效。
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

import db
import presets
import uploads
from errors import ConflictError, TagInUseError, ValidationRejected, VersionConflictError


# --------------------------------------------------------------------------- #
# 名称归一化
# --------------------------------------------------------------------------- #


def clean_name(raw: str) -> str:
    """展示用名称：全角转半角、折叠空白、去首尾空白。"""
    text = unicodedata.normalize("NFKC", raw or "")
    return re.sub(r"\s+", " ", text).strip()


def normalize_key(raw: str) -> str:
    """查重用的键：再额外去掉所有空白并转小写。

    这样「金色头箍」「金色头 箍」「金色头箍 」会命中同一条标签，
    这正是边界情况①要求的去重口径。
    """
    return re.sub(r"\s+", "", clean_name(raw)).lower()


# --------------------------------------------------------------------------- #
# 数据结构
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Tag:
    id: int
    name: str
    category: str
    tone: str
    usage_count: int = 0
    # G1：中文 name 给人看，prompt_token 给模型用；空串表示不进提示词。
    prompt_token: str = ""
    lock_level: str = "style"
    anchor_enabled: bool = True

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "tone": self.tone,
            "usage_count": self.usage_count,
            "prompt_token": self.prompt_token,
            "lock_level": self.lock_level,
            "anchor_enabled": self.anchor_enabled,
        }

    @property
    def anchors_prompt(self) -> bool:
        """这个标签是否真的会进人物锚点块。

        三个条件缺一不可：没被用户关掉、有英文 token、锁级不是纯风格。
        """
        return (
            self.anchor_enabled
            and bool(self.prompt_token.strip())
            and self.lock_level in {"immutable", "identity", "mutable"}
        )


@dataclass(frozen=True)
class Character:
    id: int
    name: str
    role_label: str
    description: str
    consistency: float | None
    prompt_anchor: str
    tone: str
    version: int
    tags: tuple[Tag, ...]
    created_at: str
    updated_at: str

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "role_label": self.role_label,
            "description": self.description,
            "consistency": self.consistency,
            "prompt_anchor": self.prompt_anchor,
            "tone": self.tone,
            "version": self.version,
            "tags": [tag.public() for tag in self.tags],
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @property
    def tag_ids(self) -> list[int]:
        return [tag.id for tag in self.tags]


def _tag_from_row(row: sqlite3.Row) -> Tag:
    keys = row.keys()
    usage = row["usage_count"] if "usage_count" in keys else 0
    # 老库在迁移前可能读不到新列；用分组默认值兜底，不让查询炸掉。
    category = row["category"]
    lock_level = row["lock_level"] if "lock_level" in keys else None
    enabled = row["anchor_enabled"] if "anchor_enabled" in keys else 1
    return Tag(
        id=row["id"],
        name=row["name"],
        category=category,
        tone=row["tone"],
        usage_count=int(usage or 0),
        prompt_token=(row["prompt_token"] if "prompt_token" in keys else "") or "",
        lock_level=lock_level or presets.default_lock_level(category),
        anchor_enabled=bool(enabled if enabled is not None else 1),
    )


def _character_from_row(row: sqlite3.Row, tags: Sequence[Tag]) -> Character:
    return Character(
        id=row["id"],
        name=row["name"],
        role_label=row["role_label"],
        description=row["description"],
        consistency=row["consistency"],
        prompt_anchor=row["prompt_anchor"],
        tone=row["tone"],
        version=row["version"],
        tags=tuple(tags),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


# --------------------------------------------------------------------------- #
# 首次播种
# --------------------------------------------------------------------------- #


STARTER_PACK_KEY = "competition-starter"
STARTER_PACK_VERSION = 2
_STARTER_IMAGES = Path(__file__).with_name("starter_images")
_STARTER_IMAGE_FILES = {
    "天命人": "destined-one.webp",
    "月影剑客": "moon-swordswoman.webp",
    "赤砂守卫": "desert-guardian.webp",
    "雾都侦探": "city-detective.webp",
    "街头舞者": "street-dancer.webp",
    "星际勘探员": "space-explorer.webp",
    "仿生向导": "android-guide.webp",
    "森林药师": "forest-herbalist.webp",
}


def _import_starter_pack(
    conn: sqlite3.Connection, user_id: int, now: str, *, legacy_seeded: bool
) -> dict[str, int]:
    """Insert missing pack entries and return the IDs of newly created characters."""
    new_characters: dict[str, int] = {}
    tag_ids: dict[str, int] = {}
    tag_presets = presets.DEMO_TAGS if legacy_seeded else presets.PRESET_TAGS
    character_presets = presets.DEMO_CHARACTERS if legacy_seeded else presets.PRESET_CHARACTERS
    for preset in tag_presets:
        key = normalize_key(preset.name)
        conn.execute(
            """
            INSERT OR IGNORE INTO tags (user_id, name, name_key, category, tone,
                              prompt_token, lock_level, anchor_enabled,
                              created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                user_id,
                preset.name,
                key,
                preset.category,
                preset.tone,
                preset.prompt_token,
                preset.lock,
                now,
                now,
            ),
        )
        existing = conn.execute(
            "SELECT id, name, category, tone, prompt_token, lock_level, anchor_enabled "
            "FROM tags WHERE user_id = ? AND name_key = ?",
            (user_id, key),
        ).fetchone()
        if existing and (
            existing["name"] == preset.name
            and existing["category"] == preset.category
            and existing["tone"] == preset.tone
            and (existing["prompt_token"] or "") == preset.prompt_token
            and existing["lock_level"] == preset.lock
            and bool(existing["anchor_enabled"])
        ):
            tag_ids[key] = int(existing["id"])

    for preset in character_presets:
        key = normalize_key(preset.name)
        cursor = conn.execute(
            """
            INSERT INTO characters
                (user_id, name, name_key, role_label, description, consistency,
                 prompt_anchor, tone, version, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, NULL, ?, ?, 1, ?, ?)
            ON CONFLICT(user_id, name_key) DO NOTHING
            """,
            (
                user_id,
                preset.name,
                key,
                preset.role_label,
                preset.description,
                preset.prompt_anchor,
                preset.tone,
                now,
                now,
            ),
        )
        if not cursor.rowcount:
            continue  # Keep existing characters and their tag links untouched.
        character_id = int(cursor.lastrowid)
        new_characters[preset.name] = character_id
        for tag_name in preset.tags:
            tag_id = tag_ids.get(normalize_key(tag_name))
            if tag_id:
                conn.execute(
                    "INSERT OR IGNORE INTO character_tags (character_id, tag_id, created_at) VALUES (?, ?, ?)",
                    (character_id, tag_id, now),
                )
    return new_characters


def _add_starter_images(
    conn: sqlite3.Connection, user_id: int, now: str, new_characters: dict[str, int]
) -> None:
    for preset in presets.PRESET_CHARACTERS:
        character_id = new_characters.get(preset.name)
        existing_character = character_id is None
        if existing_character:
            # V1 had no per-character provenance. Only backfill untouched preset
            # matches so custom characters and existing reference sets stay intact.
            row = conn.execute(
                """
                SELECT c.id FROM characters c
                WHERE c.user_id = ? AND c.name_key = ? AND c.name = ?
                  AND c.role_label = ? AND c.description = ? AND c.prompt_anchor = ?
                  AND c.tone = ? AND c.version = 1
                  AND NOT EXISTS (
                      SELECT 1 FROM character_references r WHERE r.character_id = c.id
                  )
                """,
                (user_id, normalize_key(preset.name), preset.name, preset.role_label,
                 preset.description, preset.prompt_anchor, preset.tone),
            ).fetchone()
            if row is None:
                continue
            character_id = int(row['id'])

        data = (_STARTER_IMAGES / _STARTER_IMAGE_FILES[preset.name]).read_bytes()
        mime = "image/webp"
        width, height = uploads.validate_image(data, mime)
        digest = hashlib.sha256(data).hexdigest()
        upload = uploads.save_validated_image(conn, data, mime, user_id, digest, width, height)
        conn.execute(
            "INSERT INTO character_references (character_id, upload_id, created_at) VALUES (?, ?, ?)",
            (character_id, upload["id"], now),
        )
        if existing_character:
            conn.execute(
                "UPDATE characters SET version = version + 1, updated_at = ? WHERE id = ? AND user_id = ?",
                (now, character_id, user_id),
            )


def ensure_seeded(user_id: int) -> bool:
    """Apply the starter pack once per user without overwriting edits.

    Accounts with a legacy seed marker receive only the new demo entries.
    Once recorded, later reads do not recreate entries they delete.
    """
    with db.transaction() as conn:
        row = conn.execute(
            "SELECT assets_seeded_at FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if row is None:
            return False

        applied = conn.execute(
            "SELECT version FROM user_asset_packs WHERE user_id = ? AND pack_key = ?",
            (user_id, STARTER_PACK_KEY),
        ).fetchone()
        pack_version = int(applied["version"]) if applied else 0
        if pack_version < STARTER_PACK_VERSION:
            now = db.now_iso()
            new_characters = {}
            if pack_version < 1:
                new_characters = _import_starter_pack(
                    conn, user_id, now, legacy_seeded=bool(row["assets_seeded_at"])
                )
            if pack_version < 2:
                _add_starter_images(conn, user_id, now, new_characters)
            conn.execute(
                "INSERT INTO user_asset_packs (user_id, pack_key, version, applied_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(user_id, pack_key) DO UPDATE SET version = excluded.version, applied_at = excluded.applied_at",
                (user_id, STARTER_PACK_KEY, STARTER_PACK_VERSION, now),
            )
            conn.execute(
                "UPDATE users SET assets_seeded_at = COALESCE(assets_seeded_at, ?) WHERE id = ?",
                (now, user_id),
            )
            return True
        return False


# --------------------------------------------------------------------------- #
# 标签
# --------------------------------------------------------------------------- #


def list_tags(user_id: int, *, category: str | None = None) -> list[Tag]:
    sql = """
        SELECT t.*, COUNT(ct.character_id) AS usage_count
          FROM tags t
          LEFT JOIN character_tags ct ON ct.tag_id = t.id
         WHERE t.user_id = ?
    """
    params: list[Any] = [user_id]
    if category:
        sql += " AND t.category = ?"
        params.append(category)
    sql += " GROUP BY t.id ORDER BY t.category, t.name"
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_tag_from_row(row) for row in rows]


def get_tag(user_id: int, tag_id: int) -> Tag | None:
    with db.connect() as conn:
        row = conn.execute(
            """
            SELECT t.*, COUNT(ct.character_id) AS usage_count
              FROM tags t
              LEFT JOIN character_tags ct ON ct.tag_id = t.id
             WHERE t.user_id = ? AND t.id = ?
             GROUP BY t.id
            """,
            (user_id, tag_id),
        ).fetchone()
    return _tag_from_row(row) if row else None


def _find_tag_by_key(conn: sqlite3.Connection, user_id: int, key: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM tags WHERE user_id = ? AND name_key = ?", (user_id, key)
    ).fetchone()


def create_tag(
    user_id: int,
    *,
    name: str,
    category: str,
    tone: str,
    prompt_token: str = "",
    lock_level: str | None = None,
    anchor_enabled: bool = True,
) -> tuple[Tag, bool]:
    """创建标签。重名时不报错，直接返回已有标签（`created=False`）。

    这是边界情况①的落点：前端拿到 `created=False` 就可以提示"已存在，直接使用"，
    避免用户反复试同一个名字。

    `lock_level` 留空时按分组给默认值（外观→immutable、人物→identity、
    情绪→mutable、色调/光影→style），用户不必每次都选。
    """
    display = clean_name(name)
    if not display:
        raise ValidationRejected("标签名不能为空")
    if len(display) > 24:
        raise ValidationRejected("标签名最多 24 个字符")
    if category not in presets.TAG_CATEGORIES:
        raise ValidationRejected(f"未知标签分组：{category}")
    if tone not in presets.TAG_TONES:
        raise ValidationRejected(f"未知配色：{tone}")
    level = lock_level or presets.default_lock_level(category)
    if level not in presets.TAG_LOCK_LEVELS:
        raise ValidationRejected(f"未知锁定级别：{level}")
    token = clean_name(prompt_token)
    if len(token) > 120:
        raise ValidationRejected("英文 token 最多 120 个字符")

    key = normalize_key(display)
    now = db.now_iso()
    with db.transaction() as conn:
        existing = _find_tag_by_key(conn, user_id, key)
        if existing is not None:
            return get_tag(user_id, int(existing["id"])) or _tag_from_row(existing), False
        cursor = conn.execute(
            """
            INSERT INTO tags (user_id, name, name_key, category, tone,
                              prompt_token, lock_level, anchor_enabled,
                              created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                display,
                key,
                category,
                tone,
                token,
                level,
                1 if anchor_enabled else 0,
                now,
                now,
            ),
        )
        tag_id = int(cursor.lastrowid or 0)
    tag = get_tag(user_id, tag_id)
    assert tag is not None
    return tag, True


def update_tag(
    user_id: int,
    tag_id: int,
    *,
    name: str | None = None,
    category: str | None = None,
    tone: str | None = None,
    prompt_token: str | None = None,
    lock_level: str | None = None,
    anchor_enabled: bool | None = None,
) -> Tag | None:
    assignments: list[str] = []
    values: list[Any] = []
    if name is not None:
        display = clean_name(name)
        if not display:
            raise ValidationRejected("标签名不能为空")
        assignments.extend(["name = ?", "name_key = ?"])
        values.extend([display, normalize_key(display)])
    if category is not None:
        if category not in presets.TAG_CATEGORIES:
            raise ValidationRejected(f"未知标签分组：{category}")
        assignments.append("category = ?")
        values.append(category)
    if tone is not None:
        if tone not in presets.TAG_TONES:
            raise ValidationRejected(f"未知配色：{tone}")
        assignments.append("tone = ?")
        values.append(tone)
    if prompt_token is not None:
        token = clean_name(prompt_token)
        if len(token) > 120:
            raise ValidationRejected("英文 token 最多 120 个字符")
        assignments.append("prompt_token = ?")
        values.append(token)
    if lock_level is not None:
        if lock_level not in presets.TAG_LOCK_LEVELS:
            raise ValidationRejected(f"未知锁定级别：{lock_level}")
        assignments.append("lock_level = ?")
        values.append(lock_level)
    if anchor_enabled is not None:
        assignments.append("anchor_enabled = ?")
        values.append(1 if anchor_enabled else 0)
    if not assignments:
        return get_tag(user_id, tag_id)

    assignments.append("updated_at = ?")
    values.extend([db.now_iso(), tag_id, user_id])
    with db.transaction() as conn:
        if name is not None:
            clash = _find_tag_by_key(conn, user_id, normalize_key(clean_name(name)))
            if clash is not None and int(clash["id"]) != tag_id:
                raise ConflictError(f"标签「{clash['name']}」已存在")
        cursor = conn.execute(
            f"UPDATE tags SET {', '.join(assignments)} WHERE id = ? AND user_id = ?",
            values,
        )
        if cursor.rowcount == 0:
            return None
        conn.execute(
            """UPDATE characters SET version = version + 1, updated_at = ?
               WHERE user_id = ? AND id IN
                 (SELECT character_id FROM character_tags WHERE tag_id = ?)""",
            (db.now_iso(), user_id, tag_id),
        )
    return get_tag(user_id, tag_id)


def tag_usage(user_id: int, tag_id: int) -> list[dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT c.id, c.name
              FROM character_tags ct
              JOIN characters c ON c.id = ct.character_id
             WHERE ct.tag_id = ? AND c.user_id = ?
             ORDER BY c.name
            """,
            (tag_id, user_id),
        ).fetchall()
    return [{"id": row["id"], "name": row["name"]} for row in rows]


def delete_tag(
    user_id: int,
    tag_id: int,
    *,
    force: bool = False,
    reassign_to: int | None = None,
) -> bool:
    """删除标签，默认拒绝删除仍被引用的标签。

    - 默认：有引用 → TagInUseError（409，附引用角色）
    - `force=True`：只解绑关联，角色本身保留
    - `reassign_to=<id>`：先把关联迁到目标标签，再删本体
    """
    now = db.now_iso()
    with db.transaction() as conn:
        tag = conn.execute("SELECT * FROM tags WHERE id = ? AND user_id = ?", (tag_id, user_id)).fetchone()
        if tag is None:
            return False
        used_by = [dict(row) for row in conn.execute(
            "SELECT c.id, c.name FROM character_tags ct JOIN characters c ON c.id = ct.character_id WHERE ct.tag_id = ? AND c.user_id = ? ORDER BY c.name",
            (tag_id, user_id),
        )]
        if reassign_to is not None:
            if reassign_to == tag_id:
                raise ValidationRejected("不能把标签重定向到它自己")
            target = conn.execute("SELECT category FROM tags WHERE id = ? AND user_id = ?", (reassign_to, user_id)).fetchone()
            if target is None:
                raise ValidationRejected("目标标签不存在")
            if target["category"] != tag["category"]:
                raise ValidationRejected("只能在同分组之间重定向标签")
        elif used_by and not force:
            raise TagInUseError(f"标签「{tag['name']}」仍被 {len(used_by)} 个角色使用", used_by)
        character_ids = [
            int(row["character_id"])
            for row in conn.execute(
                "SELECT character_id FROM character_tags WHERE tag_id = ?", (tag_id,)
            )
        ]
        if reassign_to is not None:
            for character_id in character_ids:
                conn.execute(
                    "INSERT OR IGNORE INTO character_tags (character_id, tag_id, created_at) VALUES (?, ?, ?)",
                    (character_id, reassign_to, now),
                )
        conn.execute("DELETE FROM character_tags WHERE tag_id = ?", (tag_id,))
        conn.execute("DELETE FROM tags WHERE id = ? AND user_id = ?", (tag_id, user_id))
        # 受影响的角色内容变了，递增版本让旧副本失效。
        if character_ids:
            placeholders = ",".join("?" for _ in character_ids)
            conn.execute(
                f"UPDATE characters SET version = version + 1, updated_at = ? WHERE id IN ({placeholders})",
                [now, *character_ids],
            )
    return True


# --------------------------------------------------------------------------- #
# 角色
# --------------------------------------------------------------------------- #


def _tags_for_characters(
    conn: sqlite3.Connection, character_ids: Sequence[int]
) -> dict[int, list[Tag]]:
    if not character_ids:
        return {}
    placeholders = ",".join("?" for _ in character_ids)
    rows = conn.execute(
        f"""
        SELECT ct.character_id, t.id, t.name, t.category, t.tone,
               t.prompt_token, t.lock_level, t.anchor_enabled
          FROM character_tags ct
          JOIN tags t ON t.id = ct.tag_id
         WHERE ct.character_id IN ({placeholders})
         ORDER BY t.category, t.name
        """,
        list(character_ids),
    ).fetchall()
    grouped: dict[int, list[Tag]] = {cid: [] for cid in character_ids}
    for row in rows:
        grouped.setdefault(int(row["character_id"]), []).append(_tag_from_row(row))
    return grouped


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def list_characters(
    user_id: int,
    *,
    query: str | None = None,
    tag_id: int | None = None,
    category: str | None = None,
) -> list[Character]:
    joins: list[str] = []
    clauses: list[str] = ["c.user_id = ?"]
    params: list[Any] = [user_id]

    if tag_id is not None or category is not None:
        joins.append("JOIN character_tags ct ON ct.character_id = c.id")
    if category is not None:
        joins.append("JOIN tags t ON t.id = ct.tag_id")
        clauses.append("t.category = ?")
        params.append(category)
    if tag_id is not None:
        clauses.append("ct.tag_id = ?")
        params.append(tag_id)
    if query:
        like = f"%{_escape_like(clean_name(query))}%"
        clauses.append(
            "(c.name LIKE ? ESCAPE '\\' OR c.role_label LIKE ? ESCAPE '\\' OR c.description LIKE ? ESCAPE '\\')"
        )
        params.extend([like, like, like])

    sql = (
        "SELECT DISTINCT c.* FROM characters c "
        + " ".join(joins)
        + " WHERE "
        + " AND ".join(clauses)
        + " ORDER BY c.updated_at DESC, c.id DESC"
    )
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        tags = _tags_for_characters(conn, [int(row["id"]) for row in rows])
    return [_character_from_row(row, tags.get(int(row["id"]), [])) for row in rows]


def get_character(user_id: int, character_id: int) -> Character | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM characters WHERE id = ? AND user_id = ?",
            (character_id, user_id),
        ).fetchone()
        if row is None:
            return None
        tags = _tags_for_characters(conn, [int(row["id"])])
    return _character_from_row(row, tags.get(int(row["id"]), []))


def _ensure_tags_owned(conn: sqlite3.Connection, user_id: int, tag_ids: Iterable[int]) -> list[int]:
    unique = sorted({int(item) for item in tag_ids})
    if not unique:
        return []
    placeholders = ",".join("?" for _ in unique)
    rows = conn.execute(
        f"SELECT id FROM tags WHERE user_id = ? AND id IN ({placeholders})",
        [user_id, *unique],
    ).fetchall()
    found = {int(row["id"]) for row in rows}
    missing = [item for item in unique if item not in found]
    if missing:
        raise ValidationRejected(f"标签不存在：{missing}")
    return unique


def create_character(
    user_id: int,
    *,
    name: str,
    role_label: str = "",
    description: str = "",
    prompt_anchor: str = "",
    tone: str = "amber",
    tag_ids: Sequence[int] = (),
) -> Character:
    display = clean_name(name)
    if not display:
        raise ValidationRejected("角色名不能为空")
    if len(display) > 40:
        raise ValidationRejected("角色名最多 40 个字符")
    if tone not in presets.TAG_TONES:
        raise ValidationRejected(f"未知配色：{tone}")

    now = db.now_iso()
    with db.transaction() as conn:
        exists = conn.execute(
            "SELECT id FROM characters WHERE user_id = ? AND name_key = ?",
            (user_id, normalize_key(display)),
        ).fetchone()
        if exists is not None:
            raise ConflictError(f"角色「{display}」已存在")
        owned = _ensure_tags_owned(conn, user_id, tag_ids)
        cursor = conn.execute(
            """
            INSERT INTO characters
                (user_id, name, name_key, role_label, description, consistency,
                 prompt_anchor, tone, version, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, NULL, ?, ?, 1, ?, ?)
            """,
            (
                user_id,
                display,
                normalize_key(display),
                clean_name(role_label),
                description.strip(),
                prompt_anchor.strip(),
                tone,
                now,
                now,
            ),
        )
        character_id = int(cursor.lastrowid or 0)
        for tag_id in owned:
            conn.execute(
                "INSERT OR IGNORE INTO character_tags (character_id, tag_id, created_at) VALUES (?, ?, ?)",
                (character_id, tag_id, now),
            )
    character = get_character(user_id, character_id)
    assert character is not None
    return character


def update_character(
    user_id: int,
    character_id: int,
    *,
    name: str | None = None,
    role_label: str | None = None,
    description: str | None = None,
    prompt_anchor: str | None = None,
    tone: str | None = None,
    expected_version: int | None = None,
    tag_ids: Sequence[int] | None = None,
) -> Character | None:
    assignments: list[str] = []
    values: list[Any] = []
    if name is not None:
        display = clean_name(name)
        if not display:
            raise ValidationRejected("角色名不能为空")
        assignments.extend(["name = ?", "name_key = ?"])
        values.extend([display, normalize_key(display)])
    if role_label is not None:
        assignments.append("role_label = ?")
        values.append(clean_name(role_label))
    if description is not None:
        assignments.append("description = ?")
        values.append(description.strip())
    if prompt_anchor is not None:
        assignments.append("prompt_anchor = ?")
        values.append(prompt_anchor.strip())
    if tone is not None:
        if tone not in presets.TAG_TONES:
            raise ValidationRejected(f"未知配色：{tone}")
        assignments.append("tone = ?")
        values.append(tone)
    if not assignments and tag_ids is None and expected_version is None:
        return get_character(user_id, character_id)

    assignments.extend(["version = version + 1", "updated_at = ?"])
    values.append(db.now_iso())

    where = "WHERE id = ? AND user_id = ?"
    params = [*values, character_id, user_id]
    if expected_version is not None:
        where += " AND version = ?"
        params.append(expected_version)

    with db.transaction() as conn:
        current = conn.execute(
            "SELECT version FROM characters WHERE id = ? AND user_id = ?", (character_id, user_id)
        ).fetchone()
        if current is None:
            return None
        if expected_version is not None and current["version"] != expected_version:
            raise VersionConflictError("该角色已被其他窗口修改，请刷新后重试", int(current["version"]))
        owned = _ensure_tags_owned(conn, user_id, tag_ids) if tag_ids is not None else None
        if name is not None:
            clash = conn.execute(
                "SELECT id, name FROM characters WHERE user_id = ? AND name_key = ? AND id <> ?",
                (user_id, normalize_key(clean_name(name)), character_id),
            ).fetchone()
            if clash is not None:
                raise ConflictError(f"角色「{clash['name']}」已存在")
        cursor = conn.execute(
            f"UPDATE characters SET {', '.join(assignments)} {where}", params
        )
        if cursor.rowcount == 0:
            current = conn.execute(
                "SELECT version FROM characters WHERE id = ? AND user_id = ?",
                (character_id, user_id),
            ).fetchone()
            if current is None:
                return None
            raise VersionConflictError(
                "该角色已被其他窗口修改，请刷新后重试", int(current["version"])
            )
        if owned is not None:
            conn.execute("DELETE FROM character_tags WHERE character_id = ?", (character_id,))
            conn.executemany(
                "INSERT INTO character_tags (character_id, tag_id, created_at) VALUES (?, ?, ?)",
                [(character_id, tag_id, db.now_iso()) for tag_id in owned],
            )
    return get_character(user_id, character_id)


def delete_character(user_id: int, character_id: int) -> bool:
    with db.transaction() as conn:
        exists = conn.execute(
            "SELECT id FROM characters WHERE id = ? AND user_id = ?", (character_id, user_id)
        ).fetchone()
        if exists is None:
            return False
        used_by: list[dict[str, Any]] = []
        for project in conn.execute(
            "SELECT id, name, storyboard FROM projects WHERE user_id = ?", (user_id,)
        ):
            try:
                doc = json.loads(project["storyboard"])
                if not isinstance(doc, dict):
                    raise ValueError("storyboard is not an object")
            except (ValueError, TypeError):
                raise ConflictError("项目故事板无法解析，不能确认角色引用，请先修复项目")
            project_ids = doc.get("character_ids")
            shots = doc.get("shots")
            if project_ids is not None and not isinstance(project_ids, list):
                raise ConflictError("项目角色绑定格式无效，不能确认角色引用")
            if shots is not None and not isinstance(shots, list):
                raise ConflictError("项目镜头格式无效，不能确认角色引用")
            if character_id in (project_ids or []):
                used_by.append({"project_id": project["id"], "project_name": project["name"], "scope": "project"})
            for shot in shots or []:
                if not isinstance(shot, dict) or (shot.get("character_ids") is not None and not isinstance(shot["character_ids"], list)):
                    raise ConflictError("项目镜头角色绑定格式无效，不能确认角色引用")
                if character_id in (shot.get("character_ids") or []):
                    used_by.append({"project_id": project["id"], "project_name": project["name"], "scope": "shot", "shot_id": shot.get("id")})
            canvas = doc.get("canvas")
            if canvas is not None:
                if not isinstance(canvas, dict) or not isinstance(canvas.get("nodes"), list):
                    raise ConflictError("画布节点格式无效，不能确认角色引用")
                for node in canvas["nodes"]:
                    if not isinstance(node, dict):
                        raise ConflictError("画布节点格式无效，不能确认角色引用")
                    node_character = node.get("characterId")
                    if node_character is not None and (type(node_character) is not int or node_character <= 0):
                        raise ConflictError("画布角色引用格式无效，不能确认角色引用")
                    if node_character == character_id:
                        used_by.append({"project_id": project["id"], "project_name": project["name"], "scope": "canvas", "node_id": node.get("id")})
            plan = doc.get("plan")
            if isinstance(plan, dict) and isinstance(plan.get("shots"), list):
                for planned in plan["shots"]:
                    agent_shot = planned.get("agent_shot") if isinstance(planned, dict) else None
                    if isinstance(agent_shot, dict):
                        ids = agent_shot.get("character_ids")
                        if ids is not None and not isinstance(ids, list):
                            raise ConflictError("项目规划角色绑定格式无效，不能确认角色引用")
                        if character_id in (ids or []):
                            used_by.append({"project_id": project["id"], "project_name": project["name"], "scope": "plan"})
        if used_by:
            raise TagInUseError("角色仍被项目或镜头引用，无法删除", used_by)
        conn.execute("DELETE FROM characters WHERE id = ? AND user_id = ?", (character_id, user_id))
        return True


def add_character_tags(
    user_id: int, character_id: int, tag_ids: Sequence[int]
) -> Character | None:
    now = db.now_iso()
    with db.transaction() as conn:
        exists = conn.execute(
            "SELECT id FROM characters WHERE id = ? AND user_id = ?",
            (character_id, user_id),
        ).fetchone()
        if exists is None:
            return None
        owned = _ensure_tags_owned(conn, user_id, tag_ids)
        for tag_id in owned:
            conn.execute(
                "INSERT OR IGNORE INTO character_tags (character_id, tag_id, created_at) VALUES (?, ?, ?)",
                (character_id, tag_id, now),
            )
        conn.execute(
            "UPDATE characters SET version = version + 1, updated_at = ? WHERE id = ?",
            (now, character_id),
        )
    return get_character(user_id, character_id)


def remove_character_tags(
    user_id: int, character_id: int, tag_ids: Sequence[int]
) -> Character | None:
    now = db.now_iso()
    unique = sorted({int(item) for item in tag_ids})
    with db.transaction() as conn:
        exists = conn.execute(
            "SELECT id FROM characters WHERE id = ? AND user_id = ?",
            (character_id, user_id),
        ).fetchone()
        if exists is None:
            return None
        if unique:
            placeholders = ",".join("?" for _ in unique)
            conn.execute(
                f"DELETE FROM character_tags WHERE character_id = ? AND tag_id IN ({placeholders})",
                [character_id, *unique],
            )
            conn.execute(
                "UPDATE characters SET version = version + 1, updated_at = ? WHERE id = ?",
                (now, character_id),
            )
    return get_character(user_id, character_id)


def replace_character_tags(
    user_id: int,
    character_id: int,
    tag_ids: Sequence[int],
    *,
    expected_version: int,
) -> Character:
    """全量替换标签；必须带版本号，避免覆盖别人的修改。"""
    now = db.now_iso()
    with db.transaction() as conn:
        owned = _ensure_tags_owned(conn, user_id, tag_ids)
        cursor = conn.execute(
            "UPDATE characters SET version = version + 1, updated_at = ? WHERE id = ? AND user_id = ? AND version = ?",
            (now, character_id, user_id, expected_version),
        )
        if cursor.rowcount == 0:
            row = conn.execute(
                "SELECT version FROM characters WHERE id = ? AND user_id = ?",
                (character_id, user_id),
            ).fetchone()
            if row is None:
                raise ValidationRejected("角色不存在")
            raise VersionConflictError(
                "该角色已被其他窗口修改，请刷新后重试", int(row["version"])
            )
        conn.execute(
            "DELETE FROM character_tags WHERE character_id = ?", (character_id,)
        )
        for tag_id in owned:
            conn.execute(
                "INSERT OR IGNORE INTO character_tags (character_id, tag_id, created_at) VALUES (?, ?, ?)",
                (character_id, tag_id, now),
            )
    character = get_character(user_id, character_id)
    assert character is not None
    return character


def reset_seed_flag(user_id: int) -> None:
    """把标记位清空，下次访问重新播种（供重置脚本使用）。"""
    with db.transaction() as conn:
        conn.execute(
            "DELETE FROM user_asset_packs WHERE user_id = ? AND pack_key = ?",
            (user_id, STARTER_PACK_KEY),
        )
        conn.execute(
            "UPDATE users SET assets_seeded_at = NULL WHERE id = ?", (user_id,)
        )
