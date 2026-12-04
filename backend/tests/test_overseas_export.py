import io
import json
import zipfile
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import overseas_export as export


def unpack(response):
    return zipfile.ZipFile(io.BytesIO(response.body))


def project(board):
    return SimpleNamespace(id=1, name="示例", version=2, storyboard=board)


def test_export_does_not_invent_subtitles_or_translation(monkeypatch):
    monkeypatch.setattr(export.repo, "get_project", lambda uid, pid: project({"shots": [{"prompt": "真实中文", "runwayPrompt": "Real English"}, {"prompt": "二"}]}))
    z = unpack(export.export_overseas(1, user=SimpleNamespace(id=7)))
    manifest = json.loads(z.read("manifest.json"))
    assert manifest["shots"][0]["prompt_en"] == "Real English"
    assert manifest["shots"][1]["prompt_en"] == ""
    assert manifest["subtitle"]["status"] == "not_provided"
    assert "subtitles.srt" not in z.namelist()
    assert "未提供字幕" in z.read("warnings.txt").decode()


def test_real_subtitles_and_isolation(monkeypatch):
    def get_project(uid, pid):
        return project({"shots": [{"prompt": "文字"}], "subtitle_srt": "1\n00:00:00,000 --> 00:00:01,000\n真实台词\n"}) if uid == 7 else None
    monkeypatch.setattr(export.repo, "get_project", get_project)
    z = unpack(export.export_overseas(1, expected_version=2, user=SimpleNamespace(id=7)))
    assert "真实台词" in z.read("subtitles.srt").decode()
    with pytest.raises(HTTPException) as forbidden:
        export.export_overseas(1, user=SimpleNamespace(id=8))
    assert forbidden.value.status_code == 404
    with pytest.raises(HTTPException) as stale:
        export.export_overseas(1, expected_version=1, user=SimpleNamespace(id=7))
    assert stale.value.status_code == 409


def test_invalid_image_reference_never_used_as_path(monkeypatch):
    monkeypatch.setattr(export.repo, "get_project", lambda uid, pid: project({"shots": [{"reference_image_id": "../../secret"}]}))
    z = unpack(export.export_overseas(1, user=SimpleNamespace(id=7)))
    assert all(".." not in name for name in z.namelist())
    assert "不可访问" in z.read("warnings.txt").decode()


def test_shot_bindings_and_platform_fields_preserved(monkeypatch):
    shot = {"character_ids": [], "platform_prompts": {"runway": "exact\ntext", "kling": "提示"}, "platform_source": "原始源"}
    monkeypatch.setattr(export.repo, "get_project", lambda uid, pid: project({"shots": [shot, {}]}))
    result = json.loads(unpack(export.export_overseas(1, user=SimpleNamespace(id=7))).read("shots.json"))
    for key, value in shot.items():
        assert result[0][key] == value
        assert key not in result[1]


@pytest.mark.parametrize("limit", ["count", "bytes"])
def test_image_limits_fail_without_partial_export(monkeypatch, limit):
    monkeypatch.setattr(export.repo, "get_project", lambda uid, pid: project({"shots": [{"reference_image_id": 1}, {"reference_image_id": 2}]}))
    monkeypatch.setattr(export, "_image", lambda uid, image_id: (b"abc", ".png", "image/png", "a" * 64))
    monkeypatch.setattr(export, "MAX_IMAGES", 1 if limit == "count" else 10)
    monkeypatch.setattr(export, "MAX_IMAGE_TOTAL_BYTES", 5 if limit == "bytes" else 100)
    with pytest.raises(HTTPException) as error:
        export.export_overseas(1, user=SimpleNamespace(id=7))
    assert error.value.status_code == 413
    assert "超过素材包上限" in error.value.detail


def test_duplicate_image_counted_once(monkeypatch):
    monkeypatch.setattr(export.repo, "get_project", lambda uid, pid: project({"shots": [{"reference_image_id": 1}, {"reference_image_id": 1}]}))
    monkeypatch.setattr(export, "_image", lambda uid, image_id: (b"abc", ".png", "image/png", "a" * 64))
    monkeypatch.setattr(export, "MAX_IMAGES", 1)
    monkeypatch.setattr(export, "MAX_IMAGE_TOTAL_BYTES", 3)
    z = unpack(export.export_overseas(1, user=SimpleNamespace(id=7)))
    assert z.namelist().count("references/1.png") == 1
