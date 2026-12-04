"""人物参考图与既有 uploads 的持久关联；启动时调用 init_db。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

import db
import deps

MAX_REFERENCES = 5
router = APIRouter(prefix="/api/v1", tags=["character-references"], dependencies=[Depends(deps.verify_origin)])


def init_db() -> None:
    """幂等迁移；必须在 db.init_db() 后、服务接收请求前调用。"""
    with db.connect() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS character_references (
            character_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
            upload_id INTEGER NOT NULL REFERENCES uploads(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            PRIMARY KEY (character_id, upload_id)
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_character_references_upload ON character_references(upload_id)")


class ReferenceCreate(BaseModel):
    upload_id: int = Field(gt=0)


def _owned_character(conn, user_id: int, character_id: int) -> None:
    if not conn.execute("SELECT 1 FROM characters WHERE id = ? AND user_id = ?", (character_id, user_id)).fetchone():
        raise HTTPException(status_code=404, detail="角色不存在")


def _reference(row) -> dict:
    return {"upload_id": row["id"], "url": f"/api/v1/uploads/{row['id']}",
            "mime": row["mime"], "bytes": row["bytes"], "width": row["width"],
            "height": row["height"], "created_at": row["reference_created_at"]}


@router.get("/characters/{character_id}/references")
def list_references(character_id: int, user=Depends(deps.require_user)) -> list[dict]:
    with db.connect() as conn:
        _owned_character(conn, user.id, character_id)
        rows = conn.execute("""SELECT u.*, r.created_at AS reference_created_at
            FROM character_references r JOIN uploads u ON u.id = r.upload_id
            WHERE r.character_id = ? AND u.user_id = ? ORDER BY r.created_at, u.id""", (character_id, user.id)).fetchall()
        return [_reference(row) for row in rows]


@router.post("/characters/{character_id}/references", status_code=201)
def add_reference(character_id: int, payload: ReferenceCreate, response: Response, user=Depends(deps.require_user)) -> dict:
    with db.transaction() as conn:
        _owned_character(conn, user.id, character_id)
        upload = conn.execute("SELECT * FROM uploads WHERE id = ? AND user_id = ?", (payload.upload_id, user.id)).fetchone()
        if upload is None:
            raise HTTPException(status_code=404, detail="图片不存在")
        existing = conn.execute("SELECT created_at FROM character_references WHERE character_id = ? AND upload_id = ?", (character_id, payload.upload_id)).fetchone()
        if existing:
            response.status_code = 200
            created_at = existing["created_at"]
        else:
            count = conn.execute("SELECT COUNT(*) AS n FROM character_references WHERE character_id = ?", (character_id,)).fetchone()["n"]
            if count >= MAX_REFERENCES:
                raise HTTPException(status_code=409, detail=f"每个角色最多 {MAX_REFERENCES} 张参考图")
            created_at = db.now_iso()
            conn.execute("INSERT INTO character_references VALUES (?, ?, ?)", (character_id, payload.upload_id, created_at))
            conn.execute("UPDATE characters SET version = version + 1, updated_at = ? WHERE id = ? AND user_id = ?", (created_at, character_id, user.id))
        result = dict(upload)
        result["reference_created_at"] = created_at
        version = conn.execute("SELECT version FROM characters WHERE id = ?", (character_id,)).fetchone()["version"]
        return {**_reference(result), "previous_version": version if existing else version - 1, "version": version}


@router.delete("/characters/{character_id}/references/{upload_id}")
def delete_reference(character_id: int, upload_id: int, user=Depends(deps.require_user)) -> dict:
    """只解绑，不删除可能被其他角色或项目使用的上传及文件。"""
    with db.transaction() as conn:
        _owned_character(conn, user.id, character_id)
        deleted = conn.execute("""DELETE FROM character_references WHERE character_id = ? AND upload_id = ?
            AND EXISTS (SELECT 1 FROM uploads WHERE id = ? AND user_id = ?)""", (character_id, upload_id, upload_id, user.id))
        if not deleted.rowcount:
            raise HTTPException(status_code=404, detail="参考图不存在")
        conn.execute("UPDATE characters SET version = version + 1, updated_at = ? WHERE id = ? AND user_id = ?", (db.now_iso(), character_id, user.id))
        version = conn.execute("SELECT version FROM characters WHERE id = ?", (character_id,)).fetchone()["version"]
        return {"previous_version": version - 1, "version": version}
