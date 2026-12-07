"""项目持久化与归属隔离测试。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import main
import repositories as repo
import security

PASSWORD = "correct-horse-battery"
STORYBOARD = {
    "style": "燃向踩点",
    "model": "即梦 Jimeng",
    "anchors": ["golden circlet"],
    "shots": [
        {
            "id": 1,
            "duration": "04s",
            "scale": "特写 ECU",
            "lens": "85mm",
            "move": "急速推镜 Crash Zoom",
            "title": "铜锣无风自鸣",
            "description": "尘埃浮动",
            "prompt": "金色头箍, 战士, 铜锣自鸣",
            "runwayPrompt": "An 85mm extreme close-up of a gong",
            "edit": "",
            "palette": "from-amber-950 via-orange-950 to-slate-950",
            "scene": "lantern",
        }
    ],
}


def ensure_user(email: str) -> None:
    if repo.get_user_by_email(email) is None:
        repo.create_user(
            email=email,
            password_hash=security.hash_password(PASSWORD),
            display_name=email.split("@")[0],
        )


def signed_in(email: str) -> TestClient:
    """返回一个已登录的客户端（独立 cookie 罐，便于测多用户隔离）。"""
    client = TestClient(main.app)
    client.__enter__()
    ensure_user(email)
    response = client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    return client


@pytest.fixture(scope="module")
def alice():
    client = signed_in("alice-proj@example.com")
    yield client
    client.__exit__(None, None, None)


@pytest.fixture(scope="module")
def bob():
    client = signed_in("bob-proj@example.com")
    yield client
    client.__exit__(None, None, None)


def test_anonymous_cannot_touch_projects():
    anonymous = TestClient(main.app)
    assert anonymous.get("/api/v1/projects").status_code == 401
    assert anonymous.post("/api/v1/projects", json={"name": "x"}).status_code == 401


def test_create_then_list(alice):
    created = alice.post(
        "/api/v1/projects", json={"name": "黑神话：最后一盏灯", "storyboard": STORYBOARD}
    )
    assert created.status_code == 201
    project_id = created.json()["id"]
    assert created.json()["storyboard"]["shots"][0]["title"] == "铜锣无风自鸣"

    listing = alice.get("/api/v1/projects")
    assert listing.status_code == 200
    ids = [item["id"] for item in listing.json()["projects"]]
    assert project_id in ids
    # 列表只回摘要，不带故事板正文。
    assert "storyboard" not in listing.json()["projects"][0]


def test_get_update_delete_roundtrip(alice):
    project_id = alice.post("/api/v1/projects", json={"name": "临时项目"}).json()["id"]

    fetched = alice.get(f"/api/v1/projects/{project_id}")
    assert fetched.status_code == 200
    assert fetched.json()["storyboard"] == {}

    updated = alice.put(
        f"/api/v1/projects/{project_id}",
        json={"name": "改过的名字", "storyboard": STORYBOARD},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "改过的名字"
    assert updated.json()["storyboard"]["style"] == "燃向踩点"

    assert alice.delete(f"/api/v1/projects/{project_id}").status_code == 204
    assert alice.get(f"/api/v1/projects/{project_id}").status_code == 404


def test_other_users_project_is_invisible(alice, bob):
    project_id = alice.post(
        "/api/v1/projects", json={"name": "Alice 私有项目", "storyboard": STORYBOARD}
    ).json()["id"]

    # 别人的项目一律 404，避免用状态码探测 id 是否存在。
    assert bob.get(f"/api/v1/projects/{project_id}").status_code == 404
    assert bob.put(f"/api/v1/projects/{project_id}", json={"name": "劫持"}).status_code == 404
    assert bob.delete(f"/api/v1/projects/{project_id}").status_code == 404

    # Alice 自己的数据完好无损。
    assert alice.get(f"/api/v1/projects/{project_id}").status_code == 200


def test_project_version_is_returned_and_bumped(alice):
    created = alice.post("/api/v1/projects", json={"name": "版本测试"}).json()
    assert created["version"] == 1

    updated = alice.put(
        f"/api/v1/projects/{created['id']}",
        json={"name": "版本测试 v2", "expected_version": 1},
    )
    assert updated.status_code == 200
    assert updated.json()["version"] == 2

    fetched = alice.get(f"/api/v1/projects/{created['id']}")
    assert fetched.json()["version"] == 2


def test_stale_project_version_is_rejected(alice):
    created = alice.post("/api/v1/projects", json={"name": "冲突测试"}).json()
    project_id = created["id"]

    first = alice.put(
        f"/api/v1/projects/{project_id}",
        json={"storyboard": {"style": "第一次"}, "expected_version": 1},
    )
    assert first.status_code == 200

    # 拿旧版本再写一次：必须 409，并且带回当前版本号
    stale = alice.put(
        f"/api/v1/projects/{project_id}",
        json={"storyboard": {"style": "基于旧版本"}, "expected_version": 1},
    )
    assert stale.status_code == 409
    assert stale.json()["current_version"] == 2

    # 冲突的那次写入不能生效
    assert alice.get(f"/api/v1/projects/{project_id}").json()["storyboard"]["style"] == "第一次"


def test_project_update_without_version_still_works(alice):
    """不带 expected_version 时保持旧行为，避免老客户端直接报错。"""
    created = alice.post("/api/v1/projects", json={"name": "兼容测试"}).json()
    response = alice.put(
        f"/api/v1/projects/{created['id']}", json={"name": "兼容测试 v2"}
    )
    assert response.status_code == 200
    assert response.json()["version"] == 2


def test_storyboard_size_limit(alice):
    oversized = {"shots": [], "blob": "x" * (513 * 1024)}
    response = alice.post("/api/v1/projects", json={"name": "超大项目", "storyboard": oversized})
    assert response.status_code == 413
    assert "上限" in response.json()["detail"]


def test_character_references_owned_and_atomic(alice, bob):
    own = alice.post('/api/v1/characters', json={'name': '项目引用角色'}).json()['id']
    other = bob.post('/api/v1/characters', json={'name': '其他用户角色'}).json()['id']
    valid = {'character_ids': [own], 'shots': [{'id': 1, 'character_ids': [own]}]}
    created = alice.post('/api/v1/projects', json={'name': '角色绑定', 'storyboard': valid})
    assert created.status_code == 201
    project = created.json()
    for invalid in ([other], [999999999], ['1'], [True]):
        for storyboard in ({'character_ids': invalid}, {'shots': [{'character_ids': invalid}]}, {'plan': {'shots': [{'agent_shot': {'character_ids': invalid}}]}}):
            assert alice.post('/api/v1/projects', json={'name': '无效', 'storyboard': storyboard}).status_code == 422
            response = alice.put(f"/api/v1/projects/{project['id']}", json={'name': '不应保存', 'storyboard': storyboard})
            assert response.status_code == 422
            assert alice.get(f"/api/v1/projects/{project['id']}").json()['storyboard'] == valid
            assert alice.get(f"/api/v1/projects/{project['id']}").json()['version'] == project['version']
    assert alice.put(f"/api/v1/projects/{project['id']}", json={'storyboard': {'shots': [{'id': 1}], 'character_ids': None}}).status_code == 200


def test_character_delete_before_project_save_rejected(alice):
    character = alice.post('/api/v1/characters', json={'name': '已删除引用角色'}).json()['id']
    project = alice.post('/api/v1/projects', json={'name': '并发删除项目'}).json()
    assert alice.delete(f'/api/v1/characters/{character}').status_code == 204
    assert alice.put(f"/api/v1/projects/{project['id']}", json={'storyboard': {'character_ids': [character]}}).status_code == 422
    assert alice.post('/api/v1/projects', json={'name': '已删除', 'storyboard': {'character_ids': [character]}}).status_code == 422


def test_planned_shot_reference_blocks_character_delete(alice):
    character = alice.post('/api/v1/characters', json={'name': '计划镜头角色'}).json()['id']
    storyboard = {'plan': {'shots': [{'agent_shot': {'character_ids': [character]}}]}}
    assert alice.post('/api/v1/projects', json={'name': '计划引用', 'storyboard': storyboard}).status_code == 201
    assert alice.delete(f'/api/v1/characters/{character}').status_code == 409


def test_canvas_references_owned_url_normalized_and_atomic(alice, bob):
    import io
    from PIL import Image

    def upload(client, color):
        data = io.BytesIO()
        Image.new('RGB', (2, 2), color).save(data, format='PNG')
        response = client.post('/api/v1/uploads', files={'file': ('image.png', data.getvalue(), 'image/png')})
        assert response.status_code == 200
        return response.json()['id']

    own_image, other_image = upload(alice, 'red'), upload(bob, 'blue')
    own_character = alice.post('/api/v1/characters', json={'name': '画布本用户角色'}).json()['id']
    other_character = bob.post('/api/v1/characters', json={'name': '画布其他用户角色'}).json()['id']
    def board(character, image):
        return {'canvas': {'nodes': [{'id': 'n', 'characterId': character, 'image': image}], 'edges': []}}
    valid = board(own_character, {'uploadId': own_image, 'url': 'https://evil.invalid/track'})
    created = alice.post('/api/v1/projects', json={'name': '画布校验', 'storyboard': valid})
    assert created.status_code == 201, created.text
    project = created.json()
    expected = f'/api/v1/uploads/{own_image}'
    assert project['storyboard']['canvas']['nodes'][0]['image']['url'] == expected
    updated = alice.put(f"/api/v1/projects/{project['id']}", json={'storyboard': valid})
    assert updated.status_code == 200
    assert updated.json()['storyboard']['canvas']['nodes'][0]['image']['url'] == expected
    baseline = updated.json()
    invalid_boards = [board(value, None) for value in (other_character, 999999999, True, '1', -1)]
    invalid_boards += [board(None, {'uploadId': value, 'url': 'https://evil.invalid'}) for value in (other_image, 999999999, True, '1', -1)]
    invalid_boards += [board(None, 'invalid'), {'canvas': {'nodes': ['invalid']}}]
    for invalid in invalid_boards:
        assert alice.post('/api/v1/projects', json={'name': '无效画布', 'storyboard': invalid}).status_code == 422
        rejected = alice.put(f"/api/v1/projects/{project['id']}", json={'name': '不应保存', 'storyboard': invalid})
        assert rejected.status_code == 422
        current = alice.get(f"/api/v1/projects/{project['id']}").json()
        assert current['storyboard'] == baseline['storyboard']
        assert current['version'] == baseline['version']
        assert current['name'] == baseline['name']
    assert alice.post('/api/v1/projects', json={'name': '空引用', 'storyboard': board(None, None)}).status_code == 201


def test_canvas_save_behind_modelscope_proxy(alice, monkeypatch):
    import deps
    from config import load_settings

    public_origin = 'https://phantomcatqaq-recut-agent.ms.show'
    monkeypatch.setenv('APP_ALLOWED_ORIGINS', public_origin)
    monkeypatch.setattr(deps, 'settings', load_settings())
    project = alice.post('/api/v1/projects', json={'name': '创空间画布保存'}).json()
    path = f"/api/v1/projects/{project['id']}"
    canvas = {
        'nodes': [{'id': 'a', 'type': 'shot', 'x': 45, 'y': 90}, {'id': 'b', 'type': 'reference'}],
        'edges': [{'id': 'a-b', 'source': 'a', 'target': 'b'}],
    }
    payload = {'expected_version': project['version'], 'storyboard': {'canvas': canvas}}
    proxy_headers = {'X-Forwarded-Proto': 'https', 'X-Forwarded-Host': 'phantomcatqaq-recut-agent.ms.show'}
    response = alice.put(path, headers={**proxy_headers, 'Origin': public_origin}, json=payload)
    assert response.status_code == 200, response.text
    assert alice.get(path).json()['storyboard']['canvas'] == canvas

    response = alice.put(path, headers={**proxy_headers, 'Origin': 'https://other-space.ms.show'}, json={'name': '不应保存'})
    assert response.status_code == 403
    assert alice.get(path).json()['name'] == project['name']


def test_canvas_character_reference_blocks_deletion(alice):
    character = alice.post('/api/v1/characters', json={'name': '画布删除保护'}).json()['id']
    storyboard = {'canvas': {'nodes': [{'id': 'canvas-node', 'characterId': character}], 'edges': []}}
    project = alice.post('/api/v1/projects', json={'name': '画布角色引用', 'storyboard': storyboard}).json()
    response = alice.delete(f'/api/v1/characters/{character}')
    assert response.status_code == 409
    assert any(item['scope'] == 'canvas' and item['node_id'] == 'canvas-node' for item in response.json()['used_by'])
    assert alice.put(f"/api/v1/projects/{project['id']}", json={'storyboard': {'canvas': {'nodes': [], 'edges': []}}}).status_code == 200
    assert alice.delete(f'/api/v1/characters/{character}').status_code == 204


def test_update_missing_project_is_404(alice):
    assert alice.put("/api/v1/projects/999999", json={"name": "x"}).status_code == 404
    assert alice.delete("/api/v1/projects/999999").status_code == 404
