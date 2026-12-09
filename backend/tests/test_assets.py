"""角色资产库：播种、CRUD、标签联动与并发边界。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import assets_repo as repo
import main
import repositories as users_repo
import security

PASSWORD = "correct-horse-battery"
APPEARANCE_TAG = "金色头箍"


def ensure_user(email: str) -> None:
    if users_repo.get_user_by_email(email) is None:
        users_repo.create_user(
            email=email,
            password_hash=security.hash_password(PASSWORD),
            display_name=email.split("@")[0],
        )


def signed_in(email: str) -> TestClient:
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
    client = signed_in("alice-assets@example.com")
    yield client
    client.__exit__(None, None, None)


@pytest.fixture(scope="module")
def bob():
    client = signed_in("bob-assets@example.com")
    yield client
    client.__exit__(None, None, None)


def tags_by_name(client: TestClient) -> dict[str, dict]:
    return {tag["name"]: tag for tag in client.get("/api/v1/tags").json()}


# --------------------------------------------------------------------------- #
# 播种
# --------------------------------------------------------------------------- #


def test_seed_creates_preset_character_and_tags(alice):
    characters = alice.get("/api/v1/characters").json()
    by_name = {item["name"]: item for item in characters}
    assert len(characters) == 8
    assert set(by_name) == {preset.name for preset in repo.presets.PRESET_CHARACTERS}
    assert all(item["tags"] for item in characters)

    character = by_name["天命人"]
    assert character["role_label"] == "齐天大圣 · 核心角色"
    assert character["prompt_anchor"] == "golden circlet, monkey warrior, brown fur"
    assert character["consistency"] is None  # 等真实比对算法接入
    assert sorted(tag["name"] for tag in character["tags"]) == sorted(
        ["棕色毛发", "金色头箍", "玄铁甲胄"]
    )

    tags = tags_by_name(alice)
    assert len(tags) == 35
    assert tags[APPEARANCE_TAG]["category"] == "appearance"
    assert tags[APPEARANCE_TAG]["usage_count"] == 1


def test_legacy_account_receives_demo_without_restoring_old_presets():
    client = signed_in("legacy-demo@example.com")
    try:
        user_id = _user_id(client)
        existing = repo.create_character(user_id, name="月影剑客", description="自定义描述")
        with repo.db.transaction() as conn:
            conn.execute(
                "UPDATE users SET assets_seeded_at = ? WHERE id = ?",
                (repo.db.now_iso(), user_id),
            )

        characters = {item["name"]: item for item in client.get("/api/v1/characters").json()}
        assert set(characters) == {preset.name for preset in repo.presets.DEMO_CHARACTERS}
        assert characters["月影剑客"]["id"] == existing.id
        assert characters["月影剑客"]["description"] == "自定义描述"
        assert characters["月影剑客"]["tags"] == []
        legacy_images = client.get(f"/api/v1/characters/{existing.id}/references").json()
        assert legacy_images == []  # This edited role must not receive a reference image.
        assert set(tags_by_name(client)) == {preset.name for preset in repo.presets.DEMO_TAGS}

        removed = characters["星际勘探员"]
        assert client.delete(f"/api/v1/characters/{removed['id']}").status_code == 204
        assert len(client.get("/api/v1/characters").json()) == len(characters) - 1
    finally:
        client.__exit__(None, None, None)


def test_starter_images_are_readable_private_and_removable(alice, bob):
    characters = alice.get('/api/v1/characters').json()
    urls = set()
    for character in characters:
        endpoint = f"/api/v1/characters/{character['id']}/references"
        reference, = alice.get(endpoint).json()
        image = alice.get(reference['url'])
        assert image.status_code == 200 and image.headers['content-type'] == 'image/webp'
        assert image.content == (repo._STARTER_IMAGES / repo._STARTER_IMAGE_FILES[character['name']]).read_bytes()
        assert bob.get(reference['url']).status_code == 404
        urls.add(reference['url'])
    assert len(urls) == 8
    assert alice.delete(f"{endpoint}/{reference['upload_id']}").status_code == 200
    alice.get('/api/v1/characters').raise_for_status()
    assert alice.get(endpoint).json() == []


def test_v1_pack_adds_images_only_to_untouched_surviving_characters():
    client = signed_in('image-upgrade@example.com')
    try:
        uid = _user_id(client)
        with repo.db.transaction() as conn:
            now = repo.db.now_iso()
            ids = repo._import_starter_pack(conn, uid, now, legacy_seeded=False)
            conn.execute('INSERT INTO user_asset_packs VALUES (?, ?, 1, ?)', (uid, repo.STARTER_PACK_KEY, now))
            conn.execute('DELETE FROM characters WHERE id = ?', (ids['森林药师'],))
            conn.execute('UPDATE characters SET version = 2 WHERE id = ?', (ids['天命人'],))
        remaining = client.get('/api/v1/characters').json()
        assert len(remaining) == 7
        for character in remaining:
            refs = client.get(f"/api/v1/characters/{character['id']}/references").json()
            assert len(refs) == (0 if character['name'] == '天命人' else 1)
    finally:
        client.__exit__(None, None, None)


def test_seed_does_not_resurrect_after_delete(alice):
    """删光之后刷新不应该把预设塞回来。"""
    for character in alice.get("/api/v1/characters").json():
        assert alice.delete(f"/api/v1/characters/{character['id']}").status_code == 204
    for tag in alice.get("/api/v1/tags").json():
        assert alice.delete(f"/api/v1/tags/{tag['id']}?force=true").status_code == 204

    assert alice.get("/api/v1/characters").json() == []
    assert alice.get("/api/v1/tags").json() == []


# --------------------------------------------------------------------------- #
# 标签：重名归一化
# --------------------------------------------------------------------------- #


def test_duplicate_tag_names_are_reused(alice):
    first = alice.post("/api/v1/tags", json={"name": "热血", "category": "emotion", "tone": "rose"})
    second = alice.post("/api/v1/tags", json={"name": "热血", "category": "emotion", "tone": "rose"})
    assert first.status_code == 201
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    assert second.json()["created"] is False


def test_tag_dedup_ignores_whitespace_and_width(alice):
    alice.post("/api/v1/tags", json={"name": "金属质感", "category": "palette", "tone": "neutral"})
    varied = alice.post(
        "/api/v1/tags", json={"name": "金属 质感", "category": "palette", "tone": "neutral"}
    )
    assert varied.status_code == 200
    assert varied.json()["created"] is False
    assert varied.json()["name"] == "金属质感"  # 保留第一次的展示名


def test_rename_to_existing_name_conflicts(alice):
    a = alice.post("/api/v1/tags", json={"name": "冷光", "category": "lighting"})
    b = alice.post("/api/v1/tags", json={"name": "暖光", "category": "lighting"})
    response = alice.patch(f"/api/v1/tags/{b.json()['id']}", json={"name": "冷光"})
    assert response.status_code == 409


# --------------------------------------------------------------------------- #
# 角色 CRUD
# --------------------------------------------------------------------------- #


def test_character_crud_and_tags(alice):
    created = alice.post(
        "/api/v1/characters",
        json={
            "name": "神秘身影",
            "role_label": "反派 · 客串",
            "description": "只在雨夜出现",
            "prompt_anchor": "silhouette, rain",
            "tone": "indigo",
        },
    )
    assert created.status_code == 201
    character = created.json()
    assert character["version"] == 1
    assert character["tags"] == []

    tag = alice.post("/api/v1/tags", json={"name": "剪影", "category": "lighting"}).json()
    patched = alice.patch(
        f"/api/v1/characters/{character['id']}/tags", json={"add": [tag["id"]]}
    )
    assert patched.status_code == 200
    assert [item["name"] for item in patched.json()["tags"]] == ["剪影"]

    renamed = alice.patch(f"/api/v1/characters/{character['id']}", json={"name": "雨夜黑影"})
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "雨夜黑影"

    assert alice.delete(f"/api/v1/characters/{character['id']}").status_code == 204
    assert alice.get(f"/api/v1/characters/{character['id']}").status_code == 404


def test_duplicate_character_name_conflicts(alice):
    alice.post("/api/v1/characters", json={"name": "替身"})
    again = alice.post("/api/v1/characters", json={"name": "替身 "})
    assert again.status_code == 409


def test_other_users_character_is_invisible(alice, bob):
    created = alice.post("/api/v1/characters", json={"name": "Alice 私有"}).json()
    assert bob.get(f"/api/v1/characters/{created['id']}").status_code == 404
    assert bob.patch(f"/api/v1/characters/{created['id']}", json={"name": "劫持"}).status_code == 404
    assert bob.delete(f"/api/v1/characters/{created['id']}").status_code == 404
    # Bob 自己的列表里看不到它
    assert all(item["name"] != "Alice 私有" for item in bob.get("/api/v1/characters").json())


# --------------------------------------------------------------------------- #
# 标签删除三策略
# --------------------------------------------------------------------------- #


def test_delete_referenced_tag_is_rejected_with_usage(bob):
    character = next(item for item in bob.get("/api/v1/characters").json() if item["name"] == "天命人")
    tag = next(item for item in character["tags"] if item["name"] == APPEARANCE_TAG)

    response = bob.delete(f"/api/v1/tags/{tag['id']}")
    assert response.status_code == 409
    body = response.json()
    assert body["used_by"][0]["name"] == "天命人"
    # 标签还在
    assert any(item["id"] == tag["id"] for item in bob.get("/api/v1/tags").json())


def test_delete_tag_with_force_keeps_character(bob):
    tag = tags_by_name(bob)[APPEARANCE_TAG]
    assert bob.delete(f"/api/v1/tags/{tag['id']}?force=true").status_code == 204

    character = next(item for item in bob.get("/api/v1/characters").json() if item["name"] == "天命人")
    assert character["name"] == "天命人"
    assert APPEARANCE_TAG not in [item["name"] for item in character["tags"]]


def test_delete_tag_with_reassign_moves_links(bob):
    source = tags_by_name(bob)["棕色毛发"]
    target = bob.post(
        "/api/v1/tags", json={"name": "深棕毛发", "category": "appearance", "tone": "amber"}
    ).json()
    assert bob.delete(f"/api/v1/tags/{source['id']}?reassign_to={target['id']}").status_code == 204

    character = next(item for item in bob.get("/api/v1/characters").json() if item["name"] == "天命人")
    names = [item["name"] for item in character["tags"]]
    assert "深棕毛发" in names
    assert "棕色毛发" not in names
    assert tags_by_name(bob)["深棕毛发"]["usage_count"] == 1


def test_reassign_across_categories_is_rejected(bob):
    source = tags_by_name(bob)["玄铁甲胄"]
    target = tags_by_name(bob)["热血"]
    response = bob.delete(f"/api/v1/tags/{source['id']}?reassign_to={target['id']}")
    assert response.status_code == 422


# --------------------------------------------------------------------------- #
# 并发：乐观锁与增量合并
# --------------------------------------------------------------------------- #


def test_stale_version_is_rejected(bob):
    character = next(item for item in bob.get("/api/v1/characters").json() if item["name"] == "天命人")
    version = character["version"]

    first = bob.patch(
        f"/api/v1/characters/{character['id']}",
        json={"description": "第一处修改", "expected_version": version},
    )
    assert first.status_code == 200
    assert first.json()["version"] == version + 1

    stale = bob.patch(
        f"/api/v1/characters/{character['id']}",
        json={"description": "基于旧版本的修改", "expected_version": version},
    )
    assert stale.status_code == 409
    assert stale.json()["current_version"] == version + 1


def test_incremental_tag_updates_merge(bob):
    character = next(item for item in bob.get("/api/v1/characters").json() if item["name"] == "天命人")
    drama = bob.post("/api/v1/tags", json={"name": "戏台", "category": "character"}).json()
    lamp = bob.post("/api/v1/tags", json={"name": "灯笼光", "category": "lighting"}).json()

    # 两个窗口各自加一个标签：都加同一个角色也不会互相覆盖
    first = bob.patch(
        f"/api/v1/characters/{character['id']}/tags", json={"add": [drama["id"]]}
    )
    second = bob.patch(
        f"/api/v1/characters/{character['id']}/tags", json={"add": [lamp["id"]]}
    )
    names = {item["name"] for item in second.json()["tags"]}
    assert {"戏台", "灯笼光"} <= names
    assert second.json()["version"] > first.json()["version"]


def test_replace_tags_requires_matching_version(bob):
    character = next(item for item in bob.get("/api/v1/characters").json() if item["name"] == "天命人")
    keeper = bob.post("/api/v1/tags", json={"name": "只留这个", "category": "emotion"}).json()
    stale = bob.put(
        f"/api/v1/characters/{character['id']}/tags",
        json={"tag_ids": [keeper["id"]], "expected_version": character["version"] - 1},
    )
    assert stale.status_code == 409

    fresh = bob.get(f"/api/v1/characters/{character['id']}").json()
    ok = bob.put(
        f"/api/v1/characters/{character['id']}/tags",
        json={"tag_ids": [keeper["id"]], "expected_version": fresh["version"]},
    )
    assert ok.status_code == 200
    assert [item["name"] for item in ok.json()["tags"]] == ["只留这个"]


def test_atomic_character_update_rejects_stale_and_invalid_tags(bob):
    character = bob.post('/api/v1/characters', json={'name': '原子保存测试'}).json()
    tag = bob.post('/api/v1/tags', json={'name': '原子标签', 'category': 'character'}).json()
    url = f"/api/v1/characters/{character['id']}"
    saved = bob.patch(url, json={'description': '新描述', 'tag_ids': [tag['id']], 'expected_version': character['version']})
    assert saved.status_code == 200
    assert saved.json()['version'] == character['version'] + 1
    stale = bob.patch(url, json={'description': '旧描述', 'tag_ids': [], 'expected_version': character['version']})
    assert stale.status_code == 409
    invalid = bob.patch(url, json={'description': '不应保存', 'tag_ids': [99999999], 'expected_version': saved.json()['version']})
    assert invalid.status_code == 422
    current = bob.get(url).json()
    assert current['description'] == '新描述'
    assert [t['id'] for t in current['tags']] == [tag['id']]
    assert current['version'] == saved.json()['version']


def test_character_delete_rejects_project_and_shot_references(bob):
    character = bob.post('/api/v1/characters', json={'name': '引用保护测试'}).json()
    project = bob.post('/api/v1/projects', json={'name': '引用项目', 'storyboard': {'character_ids': [character['id']], 'shots': [{'id': 7, 'character_ids': [character['id']]}]}})
    assert project.status_code == 201
    response = bob.delete(f"/api/v1/characters/{character['id']}")
    assert response.status_code == 409
    assert {item['scope'] for item in response.json()['used_by']} == {'project', 'shot'}
    assert bob.get(f"/api/v1/characters/{character['id']}").status_code == 200


def _user_id(client: TestClient) -> int:
    return int(client.get("/api/v1/auth/me").json()["user"]["id"])


# --------------------------------------------------------------------------- #
# G1：人物锚点（标签 → 提示词）
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def carol():
    client = signed_in("carol-anchor@example.com")
    yield client
    client.__exit__(None, None, None)


def test_preset_tags_expose_token_and_lock_level(carol):
    tags = tags_by_name(carol)
    circlet = tags[APPEARANCE_TAG]
    assert circlet["prompt_token"] == "golden circlet"
    assert circlet["lock_level"] == "immutable"
    assert circlet["anchor_enabled"] is True
    # 色调属于画面风格，不进人物锚点
    assert tags["琥珀金"]["lock_level"] == "style"


def test_character_payload_includes_compiled_anchor(carol):
    character = next(item for item in carol.get("/api/v1/characters").json() if item["name"] == "天命人")
    anchor = character["anchor"]
    assert anchor["name"] == "天命人"
    # 三个外观标签 + prompt_anchor 字段，去重后合并进 immutable
    for token in ("golden circlet", "brown fur", "dark iron armor", "monkey warrior"):
        assert token in anchor["immutable"], token
    labels = {item["label"] for item in anchor["sources"]}
    assert APPEARANCE_TAG in labels


def test_anchor_endpoint_matches_embedded_anchor(carol):
    character = next(item for item in carol.get("/api/v1/characters").json() if item["name"] == "天命人")
    standalone = carol.get(f"/api/v1/characters/{character['id']}/anchor").json()
    assert standalone["immutable"] == character["anchor"]["immutable"]


def test_tag_lock_level_defaults_by_category(carol):
    created = carol.post(
        "/api/v1/tags", json={"name": "断裂披风", "category": "appearance"}
    ).json()
    assert created["lock_level"] == "immutable"
    mood = carol.post("/api/v1/tags", json={"name": "恍惚", "category": "emotion"}).json()
    assert mood["lock_level"] == "mutable"


def test_tag_anchor_fields_are_editable(carol):
    created = carol.post(
        "/api/v1/tags",
        json={
            "name": "玉面獠牙",
            "category": "appearance",
            "prompt_token": "jade fanged mask",
        },
    ).json()
    assert created["prompt_token"] == "jade fanged mask"

    updated = carol.patch(
        f"/api/v1/tags/{created['id']}",
        json={"prompt_token": "jade mask", "lock_level": "mutable"},
    ).json()
    assert updated["prompt_token"] == "jade mask"
    assert updated["lock_level"] == "mutable"


def test_invalid_lock_level_is_rejected(carol):
    response = carol.post(
        "/api/v1/tags",
        json={"name": "非法锁级", "category": "appearance", "lock_level": "nope"},
    )
    assert response.status_code == 422


def test_tokenless_tag_does_not_enter_anchor(carol):
    """只做筛选的标签（没英文 token）不应污染锚点。"""
    tag = carol.post(
        "/api/v1/tags", json={"name": "仅用于筛选", "category": "appearance"}
    ).json()
    character = next(item for item in carol.get("/api/v1/characters").json() if item["name"] == "天命人")
    updated = carol.patch(
        f"/api/v1/characters/{character['id']}/tags", json={"add": [tag["id"]]}
    ).json()
    assert "仅用于筛选" in {item["name"] for item in updated["tags"]}
    assert "仅用于筛选" not in updated["anchor"]["immutable"]


def test_anchor_meta_exposes_lock_levels(carol):
    meta = carol.get("/api/v1/anchors/meta").json()
    values = {item["value"]: item for item in meta["lock_levels"]}
    assert values["immutable"]["injected"] is True
    assert values["style"]["injected"] is False
    assert meta["limits"]["immutable"] >= 1
