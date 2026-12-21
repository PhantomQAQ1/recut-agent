"""参考首帧的上传与读取。

设计要点：
- 文件按 sha256 命名落盘，同一张图重复上传自动复用（省空间、省带宽）。
- 图片**必须鉴权访问**：不做公开静态目录，否则换个 id 就能看别人的素材。
- 使用 Pillow 验证完整图片并限制解码资源。
"""

from __future__ import annotations

import errno
import hashlib
import io
import os
import tempfile
import warnings

from PIL import Image, UnidentifiedImageError
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

import db
from config import settings
from deps import require_user

router = APIRouter(prefix="/api/v1/uploads", tags=["uploads"])

ALLOWED = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
}
MAX_BYTES = 5 * 1024 * 1024
CHUNK = 512 * 1024


def upload_root() -> Path:
    root = Path(settings.upload_dir)
    root.mkdir(parents=True, exist_ok=True)
    return root


MAX_PIXELS = 20_000_000
MAX_FRAMES = 100
MAX_FRAME_PIXELS = 40_000_000
FORMATS = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}


def validate_image(data: bytes, mime: str) -> tuple[int, int]:
    """验证声明格式、结构和每帧实际解码；限制尺寸及动画总工作量。"""
    if not data or len(data) > MAX_BYTES or mime not in FORMATS:
        raise ValueError("图片格式无效或超过大小上限")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=[FORMATS[mime]]) as image:
                width, height = image.size
                if width <= 0 or height <= 0 or width * height > MAX_PIXELS:
                    raise ValueError("图片尺寸超过上限")
                image.verify()
            with Image.open(io.BytesIO(data), formats=[FORMATS[mime]]) as image:
                total = 0
                for index in range(MAX_FRAMES + 1):
                    try:
                        image.seek(index)
                    except EOFError:
                        break
                    if index == MAX_FRAMES:
                        raise ValueError("图片帧数超过上限")
                    w, h = image.size
                    total += w * h
                    if w <= 0 or h <= 0 or w * h > MAX_PIXELS or total > MAX_FRAME_PIXELS:
                        raise ValueError("图片解码资源超过上限")
                    image.load()
        return width, height
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning, EOFError) as exc:
        raise ValueError("图片损坏或格式不匹配") from exc


def _image_size(data: bytes) -> tuple[int | None, int | None]:
    """兼容内部调用，返回已验证图片尺寸。"""
    for mime in ALLOWED:
        try:
            return validate_image(data, mime)
        except ValueError:
            pass
    return None, None


def publish_image(data: bytes, mime: str) -> tuple[Path, bool]:
    """调用方持有数据库写锁；不覆盖现有路径，完整写入后原子发布。"""
    path = upload_root() / f"{hashlib.sha256(data).hexdigest()}{ALLOWED[mime]}"

    def check_existing() -> None:
        if path.is_symlink() or not path.is_file():
            raise ValueError("图片存储路径无效")
        with path.open("rb") as stream:
            if stream.read(MAX_BYTES + 1) != data:
                raise ValueError("图片存储文件冲突")

    if path.exists() or path.is_symlink():
        check_existing()
        return path, False
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".upload-", delete=False) as stream:
            name = stream.name
            stream.write(data)
        try:
            os.link(name, path)
        except FileExistsError:
            check_existing()
            return path, False
        except OSError as exc:
            if exc.errno not in (errno.EOPNOTSUPP, errno.ENOSYS):
                raise
            # All publishers hold the same SQLite write lock. Under that lock,
            # recheck the destination before the atomic same-directory rename.
            if path.exists() or path.is_symlink():
                check_existing()
                return path, False
            os.replace(name, path)
            name = None
        return path, True
    finally:
        if name is not None:
            try:
                os.unlink(name)
            except OSError:
                pass


def _row(cursor_row) -> dict[str, Any]:
    return {
        "id": cursor_row["id"],
        "url": f"/api/v1/uploads/{cursor_row['id']}",
        "mime": cursor_row["mime"],
        "bytes": cursor_row["bytes"],
        "width": cursor_row["width"],
        "height": cursor_row["height"],
    }


@router.post("")
async def create_upload(
    file: UploadFile = File(...), user=Depends(require_user)
) -> dict[str, Any]:
    mime = (file.content_type or "").split(";")[0].strip().lower()
    if mime not in ALLOWED:
        raise HTTPException(status_code=422, detail="只支持 PNG / JPEG / WEBP 图片")

    buffer = io.BytesIO()
    try:
        while chunk := await file.read(CHUNK):
            buffer.write(chunk)
            if buffer.tell() > MAX_BYTES:
                raise HTTPException(status_code=413, detail="图片超过 5MB 上限")
    finally:
        await file.close()
    data = buffer.getvalue()
    if not data:
        raise HTTPException(status_code=422, detail="上传的图片是空文件")

    return await run_in_threadpool(_save_upload, data, mime, user.id)


def _save_upload(data: bytes, mime: str, user_id: int) -> dict[str, Any]:
    try:
        width, height = validate_image(data, mime)
    except ValueError:
        raise HTTPException(status_code=422, detail="图片损坏、格式不匹配或超过解码资源上限")

    digest = hashlib.sha256(data).hexdigest()
    with db.transaction() as conn:
        try:
            row = save_validated_image(conn, data, mime, user_id, digest, width, height)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
    return _row(row)


def save_validated_image(conn, data: bytes, mime: str, user_id: int, digest: str, width: int, height: int):
    """Publish bytes and reuse or insert the owner's upload, inside a write transaction."""
    existing = conn.execute(
        "SELECT * FROM uploads WHERE user_id = ? AND sha256 = ?", (user_id, digest)
    ).fetchone()
    if existing is not None and (existing["mime"] != mime or existing["bytes"] != len(data)):
        raise ValueError("图片存储元数据冲突")
    try:
        publish_image(data, mime)
    except ValueError as error:
        raise ValueError("图片存储文件冲突") from error
    if existing is not None:
        return existing
    cursor = conn.execute(
        """
        INSERT INTO uploads (user_id, sha256, mime, bytes, width, height, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, digest, mime, len(data), width, height, db.now_iso()),
    )
    return conn.execute("SELECT * FROM uploads WHERE id = ?", (cursor.lastrowid,)).fetchone()


@router.get("/{upload_id}")
def read_upload(upload_id: int, user=Depends(require_user)) -> FileResponse:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM uploads WHERE id = ? AND user_id = ?", (upload_id, user.id)
        ).fetchone()
    if row is None:
        # 别人的图片同样返回 404，避免用状态码探测 id 是否存在
        raise HTTPException(status_code=404, detail="图片不存在")

    path = upload_root() / f"{row['sha256']}{ALLOWED.get(row['mime'], '')}"
    if not path.exists():
        raise HTTPException(status_code=404, detail="图片文件已丢失")
    return FileResponse(
        path,
        media_type=row["mime"],
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )
