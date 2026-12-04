from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import character_references as refs
import db
import deps


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "database_path", lambda: str(tmp_path / "test.db"))
    db.init_db()
    refs.init_db()
    refs.init_db()
    with db.connect() as conn:
        for uid in (1, 2):
            conn.execute("INSERT INTO users(id,email,password_hash,display_name,created_at,updated_at) VALUES (?,?,?,?,?,?)", (uid, f"{uid}@x.test", "x", "x", "now", "now"))
            conn.execute("INSERT INTO characters(id,user_id,name,name_key,created_at,updated_at) VALUES (?,?,?,?,?,?)", (uid, uid, f"c{uid}", f"c{uid}", "now", "now"))
        for i in range(1, 8):
            conn.execute("INSERT INTO uploads(id,user_id,sha256,mime,bytes,created_at) VALUES (?,?,?,?,?,?)", (i, 2 if i == 7 else 1, str(i), "image/png", 5, "now"))
    app = FastAPI()
    app.include_router(refs.router)
    app.dependency_overrides[deps.require_user] = lambda: SimpleNamespace(id=1)
    with TestClient(app) as client:
        yield client


def test_association_ownership_limits_and_delete(setup):
    c = setup
    base = "/api/v1/characters/1/references"
    assert c.get("/api/v1/characters/2/references").status_code == 404
    assert c.post(base, json={"upload_id": 7}).status_code == 404
    assert c.post("/api/v1/characters/2/references", json={"upload_id": 1}).status_code == 404
    for i in range(1, 6):
        r = c.post(base, json={"upload_id": i})
        assert r.status_code == 201
        assert r.json()["url"] == f"/api/v1/uploads/{i}"
        assert (r.json()["previous_version"], r.json()["version"]) == (i, i + 1)
    duplicate = c.post(base, json={"upload_id": 1})
    assert duplicate.status_code == 200
    assert (duplicate.json()["previous_version"], duplicate.json()["version"]) == (6, 6)
    assert c.post(base, json={"upload_id": 6}).status_code == 409
    assert len(c.get(base).json()) == 5
    with db.connect() as conn:
        assert conn.execute("SELECT version FROM characters WHERE id=1").fetchone()[0] == 6
    removed = c.delete(base + "/1")
    assert removed.status_code == 200
    assert removed.json() == {"previous_version": 6, "version": 7}
    assert c.delete(base + "/1").status_code == 404
    assert c.post(base, json={"upload_id": 6}).status_code == 201
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM uploads WHERE id=1").fetchone()[0] == 1
        assert conn.execute("SELECT version FROM characters WHERE id=1").fetchone()[0] == 8
        conn.execute("DELETE FROM characters WHERE id=1")
        assert conn.execute("SELECT COUNT(*) FROM character_references").fetchone()[0] == 0


def test_concurrent_adds_report_atomic_version_transitions(setup):
    barrier = Barrier(2)

    def add(upload_id):
        barrier.wait()
        return setup.post('/api/v1/characters/1/references', json={'upload_id': upload_id})

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(add, [1, 2]))
    assert all(result.status_code == 201 for result in results)
    assert sorted((result.json()['previous_version'], result.json()['version']) for result in results) == [(1, 2), (2, 3)]


def test_intervening_character_edit_is_visible_in_transition(setup):
    with db.transaction() as conn:
        conn.execute("UPDATE characters SET name = 'other client', version = version + 1 WHERE id = 1")
    response = setup.post('/api/v1/characters/1/references', json={'upload_id': 1})
    assert response.json()['previous_version'] == 2
    assert response.json()['version'] == 3
    # A client whose editor began at version 1 must not advance to version 3.


def test_origin_and_invalid_id(setup):
    base = "/api/v1/characters/1/references"
    assert setup.post(base, json={"upload_id": 0}).status_code == 422
    assert setup.post(base, json={"upload_id": 1}, headers={"origin": "https://evil.example"}).status_code == 403
