"""导出包的内部一致性测试；不代表任何剪映版本已验证兼容。"""
import io
import json
import zipfile
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from PIL import Image

import exports


def _project(shots):
    return SimpleNamespace(name="测试", version=3, storyboard={"shots": shots})


def test_export_archive_consistency_and_fallback(monkeypatch):
    shot = {"duration": "04s", "title": "镜头", "prompt": "提示", "reference_image_id": 8}
    monkeypatch.setattr(exports.repo, "get_project", lambda uid, pid: _project([shot, {"duration": "06s", "reference_image_id": 9}]))
    png = io.BytesIO()
    Image.new("RGB", (7, 5), "red").save(png, format="JPEG")
    monkeypatch.setattr(exports, "_load_reference", lambda uid, upload_id: png.getvalue() if upload_id == 8 else None)
    response = exports.export_jianying(1, expected_version=3, user=SimpleNamespace(id=1))
    with zipfile.ZipFile(io.BytesIO(response.body)) as archive:
        root = "recut-draft/"
        content = json.loads(archive.read(root + "draft_content.json"))
        meta = json.loads(archive.read(root + "draft_meta_info.json"))
        assert content["id"] == meta["draft_id"]
        assert content["duration"] == meta["tm_duration"] == 10_000_000
        videos = content["materials"]["videos"]
        for material, expected_size in zip(videos, [(7, 5), (64, 36)]):
            with Image.open(io.BytesIO(archive.read(root + material["path"]))) as image:
                assert image.format == "PNG"
                assert image.size == expected_size == (material["width"], material["height"])
        assert "SHOT 02" in archive.read(root + "warnings.txt").decode()
        assert "00:00:04,000 --> 00:00:10,000" in archive.read(root + "shots.srt").decode()
        assert "未经 Windows 剪映实测" in archive.read(root + "README.txt").decode()


def test_export_rejects_stale_and_invalid_duration(monkeypatch):
    monkeypatch.setattr(exports.repo, "get_project", lambda uid, pid: _project([{"duration": "00s"}]))
    with pytest.raises(HTTPException) as stale:
        exports.export_jianying(1, expected_version=2, user=SimpleNamespace(id=1))
    assert stale.value.status_code == 409
    with pytest.raises(HTTPException) as invalid:
        exports.export_jianying(1, expected_version=3, user=SimpleNamespace(id=1))
    assert invalid.value.status_code == 422
