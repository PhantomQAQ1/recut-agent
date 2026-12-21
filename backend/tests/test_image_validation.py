"""上传与迁移共享的图片验证回归测试。"""
import base64
import errno
import io
import hashlib

import pytest
from PIL import Image

import data_port
import uploads
from errors import ValidationRejected


def make_image(fmt="PNG", size=(2, 3)):
    output = io.BytesIO()
    Image.new("RGB", size, "red").save(output, format=fmt)
    return output.getvalue()


@pytest.mark.parametrize("fmt,mime", [("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")])
def test_formats_decode_fully(fmt, mime):
    data = make_image(fmt)
    assert uploads.validate_image(data, mime) == (2, 3)
    assert data_port._valid_image(data, mime)
    assert not data_port._valid_image(data[:-10], mime)
    other = "image/jpeg" if mime != "image/jpeg" else "image/png"
    assert not data_port._valid_image(data, other)


def test_rejects_forged_header_and_resource_limits(monkeypatch):
    forged = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + b"\x00" * 20
    assert not data_port._valid_image(forged, "image/png")
    monkeypatch.setattr(uploads, "MAX_PIXELS", 5)
    assert not data_port._valid_image(make_image(), "image/png")
    with pytest.raises(ValidationRejected):
        data_port._decode_images([{"source_id": 1, "mime": "image/png", "data": base64.b64encode(make_image()).decode()}])


def test_publish_is_atomic_and_checks_existing(tmp_path, monkeypatch):
    monkeypatch.setattr(uploads, "upload_root", lambda: tmp_path)
    data = make_image()
    path, created = uploads.publish_image(data, "image/png")
    assert created and path.read_bytes() == data
    assert uploads.publish_image(data, "image/png") == (path, False)
    path.write_bytes(b"corrupt")
    with pytest.raises(ValueError):
        uploads.publish_image(data, "image/png")
    assert path.read_bytes() == b"corrupt"
    path.unlink()
    assert uploads.publish_image(data, "image/png") == (path, True)
    assert not list(tmp_path.glob(".upload-*"))


def test_publish_when_hardlinks_unsupported(tmp_path, monkeypatch):
    monkeypatch.setattr(uploads, "upload_root", lambda: tmp_path)
    def unsupported(*args):
        raise OSError(errno.EOPNOTSUPP, "Operation not supported")
    monkeypatch.setattr(uploads.os, "link", unsupported)
    data = make_image()
    path, created = uploads.publish_image(data, "image/png")
    assert created and path.read_bytes() == data
    assert uploads.publish_image(data, "image/png") == (path, False)
    path.write_bytes(b"corrupt")
    with pytest.raises(ValueError):
        uploads.publish_image(data, "image/png")
    assert path.read_bytes() == b"corrupt"
    assert not list(tmp_path.glob(".upload-*"))


def test_publish_rejects_symlink(tmp_path, monkeypatch):
    monkeypatch.setattr(uploads, "upload_root", lambda: tmp_path)
    data = make_image()
    path = tmp_path / (hashlib.sha256(data).hexdigest() + ".png")
    try:
        path.symlink_to(tmp_path / "missing")
    except OSError:
        pytest.skip("环境不允许创建符号链接")
    with pytest.raises(ValueError):
        uploads.publish_image(data, "image/png")


def test_animation_work_limit(monkeypatch):
    output = io.BytesIO()
    frames = [Image.new("RGB", (2, 2), color) for color in ("red", "blue")]
    frames[0].save(output, format="WEBP", save_all=True, append_images=frames[1:], duration=50, loop=0)
    monkeypatch.setattr(uploads, "MAX_FRAMES", 1)
    assert not data_port._valid_image(output.getvalue(), "image/webp")
