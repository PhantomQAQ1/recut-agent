"""导出/导入通道的测试：能搬过去、重复导入不产生副本。"""

from __future__ import annotations

from uuid import uuid4

import io
from PIL import Image
import pytest
from fastapi.testclient import TestClient

import main
import repositories as repo
import security

def image_bytes(color="red"):
    output = io.BytesIO()
    Image.new("RGB", (1, 1), color).save(output, format="PNG")
    return output.getvalue()


PASSWORD = "correct-horse-battery"


@pytest.fixture()
def client():
    with TestClient(main.app) as test_client:
        email = f"data-{uuid4().hex[:8]}@example.com"
        repo.create_user(
            email=email,
            password_hash=security.hash_password(PASSWORD),
            display_name="数据员",
            role="member",
        )
        response = test_client.post(
            "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
        )
        assert response.status_code == 200
        yield test_client


PAYLOAD = {
    "version": 1,
    "tags": [{"name": "搬迁标签", "category": "character", "tone": "neutral"}],
    "characters": [
        {"name": "搬迁角色", "role_label": "配角", "prompt_anchor": "silhouette", "tags": ["搬迁标签"]}
    ],
    "projects": [{"name": "搬迁项目", "storyboard": {"idea": "一段用来验证搬运的梗概"}}],
}


def test_export_shape(client):
    data = client.get("/api/v1/data/export").json()
    assert data["version"] == 2
    assert isinstance(data["projects"], list)
    assert isinstance(data["characters"], list)
    assert isinstance(data["tags"], list)
    # 不能泄露密码哈希之类的东西
    assert "password_hash" not in str(data)


def test_import_then_export_round_trip(client):
    created = client.post("/api/v1/data/import", json=PAYLOAD)
    assert created.status_code == 200
    body = created.json()
    assert body["created_projects"] == 1
    assert body["created_characters"] == 1
    assert body["created_tags"] == 1

    data = client.get("/api/v1/data/export").json()
    assert "搬迁项目" in [item["name"] for item in data["projects"]]
    assert "搬迁角色" in [item["name"] for item in data["characters"]]
    character = next(item for item in data["characters"] if item["name"] == "搬迁角色")
    assert character["tags"] == ["搬迁标签"]


def test_import_twice_skips_duplicates(client):
    client.post("/api/v1/data/import", json=PAYLOAD)
    again = client.post("/api/v1/data/import", json=PAYLOAD).json()
    assert again["created_projects"] == 0
    assert again["created_characters"] == 0
    assert "搬迁项目" in again["skipped_projects"]
    assert "搬迁角色" in again["skipped_characters"]


def test_import_rejects_unknown_version(client):
    response = client.post("/api/v1/data/import", json={"version": 99})
    assert response.status_code == 422


def test_v2_remaps_only_imported_characters_and_clears_unknown(client):
    payload = {
        "version": 2,
        "characters": [{"source_id": 123456, "name": "安全角色"}],
        "projects": [{"name": "安全项目", "storyboard": {
            "character_ids": [123456, 999999, True],
            "shots": [{"character_ids": [123456], "reference_image_id": 77}],
            "plan": {"shots": [{"agent_shot": {"character_ids": [123456]}}]},
        }}],
    }
    response = client.post("/api/v1/data/import", json=payload)
    assert response.status_code == 200
    assert response.json()["unresolved_references"] == 3
    data = client.get("/api/v1/data/export").json()
    char = next(c for c in data["characters"] if c["name"] == "安全角色")
    storyboard = next(p["storyboard"] for p in data["projects"] if p["name"] == "安全项目")
    assert storyboard["character_ids"] == [char["source_id"]]
    assert storyboard["shots"][0]["character_ids"] == [char["source_id"]]
    assert storyboard["shots"][0]["reference_image_id"] is None
    assert storyboard["plan"]["shots"][0]["agent_shot"]["character_ids"] == [char["source_id"]]


def test_v2_rejects_duplicate_source_ids_before_writes(client):
    response = client.post("/api/v1/data/import", json={"version": 2, "tags": [{"name": "不应创建"}], "characters": [{"source_id": 1}, {"source_id": 1}]})
    assert response.status_code == 422
    assert not any(t["name"] == "不应创建" for t in client.get("/api/v1/data/export").json()["tags"])


def test_tag_fields_round_trip_and_missing_tag_warning(client):
    payload = {"version": 2, "tags": [{"name": "完整标签", "category": "character", "tone": "neutral", "prompt_token": "blue hair", "lock_level": "identity", "anchor_enabled": False}], "characters": [{"source_id": 1, "name": "标签角色", "tags": ["完整标签", "缺失标签"]}]}
    result = client.post("/api/v1/data/import", json=payload)
    assert result.status_code == 200
    assert any("缺失标签" in w for w in result.json()["warnings"])
    data = client.get("/api/v1/data/export").json()
    tag = next(t for t in data["tags"] if t["name"] == "完整标签")
    assert (tag["prompt_token"], tag["lock_level"], tag["anchor_enabled"]) == ("blue hair", "identity", False)


def test_v2_image_round_trip_for_shot_and_character(client):
    import base64
    image = image_bytes()
    payload = {"version": 2, "images": [{"source_id": 9001, "mime": "image/png", "data": base64.b64encode(image).decode()}], "characters": [{"source_id": 9002, "name": "图片角色", "reference_image_ids": [9001]}], "projects": [{"name": "图片项目", "storyboard": {"shots": [{"reference_image_id": 9001}]}}]}
    result = client.post("/api/v1/data/import", json=payload)
    assert result.status_code == 200
    exported = client.get("/api/v1/data/export").json()
    char = next(c for c in exported["characters"] if c["name"] == "图片角色")
    shot = next(p for p in exported["projects"] if p["name"] == "图片项目")["storyboard"]["shots"][0]
    target = char["reference_image_ids"][0]
    assert target == shot["reference_image_id"]
    assert client.get(f"/api/v1/uploads/{target}").content == image
    assert any(i["source_id"] == target and base64.b64decode(i["data"]) == image for i in exported["images"])


def test_invalid_images_rejected_before_creating_assets(client):
    payload = {"version": 2, "images": [{"source_id": 1, "mime": "image/png", "data": "eA=="}], "tags": [{"name": "图片失败标签"}]}
    assert client.post("/api/v1/data/import", json=payload).status_code == 422
    assert not any(t["name"] == "图片失败标签" for t in client.get("/api/v1/data/export").json()["tags"])


def test_export_only_referenced_uploads(client):
    image = image_bytes()
    other = image_bytes("blue")
    a = client.post("/api/v1/uploads", files={"file": ("a.png", image, "image/png")}).json()["id"]
    b = client.post("/api/v1/uploads", files={"file": ("b.png", other, "image/png")}).json()["id"]
    project = client.post("/api/v1/projects", json={"name": "白名单项目", "storyboard": {"shots": [{"reference_image_id": a}]}})
    assert project.status_code == 201
    result = client.get("/api/v1/data/export")
    assert result.status_code == 200
    images = result.json()["images"]
    assert [item["source_id"] for item in images] == [a]
    assert b not in [item["source_id"] for item in images]
    import hashlib
    assert images[0]["bytes"] == len(image)
    assert images[0]["sha256"] == hashlib.sha256(image).hexdigest()


def test_canvas_image_and_character_round_trip(client):
    import base64
    image = image_bytes("green")
    payload = {"version": 2, "images": [{"source_id": 80001, "mime": "image/png", "data": base64.b64encode(image).decode()}],
               "characters": [{"source_id": 80002, "name": "画布角色"}],
               "projects": [{"name": "画布项目", "storyboard": {"canvas": {"nodes": [
                   {"id": "n", "characterId": 80002, "image": {"uploadId": 80001, "url": "https://evil.invalid/old"}},
               ], "edges": []}}}]}
    response = client.post("/api/v1/data/import", json=payload)
    assert response.status_code == 200
    assert response.json()["unresolved_references"] == 0
    exported = client.get("/api/v1/data/export").json()
    node = next(p for p in exported["projects"] if p["name"] == "画布项目")["storyboard"]["canvas"]["nodes"][0]
    character = next(c for c in exported["characters"] if c["name"] == "画布角色")
    assert node["characterId"] == character["source_id"]
    image_id = node["image"]["uploadId"]
    assert node["image"]["url"] == f"/api/v1/uploads/{image_id}"
    assert any(i["source_id"] == image_id and base64.b64decode(i["data"]) == image for i in exported["images"])


def test_canvas_unresolved_references_clear_without_touching_other_fields():
    import data_port
    original = {"canvas": {"nodes": [
        {"characterId": True, "image": {"uploadId": True, "url": "/api/v1/uploads/1"}},
        {"characterId": 2, "image": {"uploadId": 2, "url": "external"}},
        {"characterId": None, "image": None}, "invalid",
    ]}, "other": {"characterId": 2, "image": {"uploadId": 2}}}
    result, unresolved = data_port._remap_storyboard(original, {1: 10}, {1: 20})
    assert unresolved == 4
    assert result["canvas"]["nodes"][0]["characterId"] is None
    assert result["canvas"]["nodes"][0]["image"] is None
    assert result["canvas"]["nodes"][1]["characterId"] is None
    assert result["canvas"]["nodes"][1]["image"] is None
    assert result["other"] == original["other"]
    assert original["canvas"]["nodes"][0]["characterId"] is True


def test_canvas_export_rejects_foreign_and_invalid_image_ids(client):
    import db
    import json
    project = client.post("/api/v1/projects", json={"name": "画布安全", "storyboard": {}}).json()
    for image_id in (True, 999999999):
        with db.transaction() as conn:
            conn.execute("UPDATE projects SET storyboard = ? WHERE id = ?", (json.dumps({"canvas": {"nodes": [{"image": {"uploadId": image_id}}]}}), project["id"]))
        assert client.get("/api/v1/data/export").status_code == 422


def test_image_digest_and_length_mismatch_rejected(client):
    import base64
    image = image_bytes()
    data = base64.b64encode(image).decode()
    for fields in ({"bytes": 1}, {"sha256": "0" * 64}):
        result = client.post("/api/v1/data/import", json={"version": 2, "images": [{"source_id": 1, "mime": "image/png", "data": data, **fields}]})
        assert result.status_code == 422
