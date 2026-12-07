"""Import must roll back database changes and only clean up files it created."""
import hashlib

import pytest

import data_port
import db
from test_data_port import client


def test_import_rolls_back_all_rows_on_late_failure(client, monkeypatch):
    def fail(*args):
        raise RuntimeError("injected project failure")

    monkeypatch.setattr(data_port.repo, "_validate_character_references", fail)
    payload = {"version": 1, "tags": [{"name": "atomic-tag"}],
               "characters": [{"name": "atomic-character", "tags": ["atomic-tag"]}],
               "projects": [{"name": "atomic-project", "storyboard": {}}]}
    with pytest.raises(RuntimeError, match="injected project failure"):
        client.post("/api/v1/data/import", json=payload)
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) FROM tags WHERE name = 'atomic-tag'").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM characters WHERE name = 'atomic-character'").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM projects WHERE name = 'atomic-project'").fetchone()[0] == 0


def test_failed_import_cleans_only_new_files(client, monkeypatch, tmp_path):
    new, existing = b"new image content", b"existing image content"
    monkeypatch.setattr(data_port, "_decode_images", lambda _: [(1, "image/png", new), (2, "image/png", existing)])
    monkeypatch.setattr(data_port.uploads, "upload_root", lambda: tmp_path)
    old_path = tmp_path / (hashlib.sha256(existing).hexdigest() + ".png")
    old_path.write_bytes(existing)
    monkeypatch.setattr(data_port.repo, "_validate_character_references", lambda *args: (_ for _ in ()).throw(RuntimeError("injected")))
    with pytest.raises(RuntimeError, match="injected"):
        client.post("/api/v1/data/import", json={"version": 2, "images": [], "projects": [{"name": "failure"}]})
    assert old_path.read_bytes() == existing
    assert not (tmp_path / (hashlib.sha256(new).hexdigest() + ".png")).exists()
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) FROM uploads WHERE sha256 IN (?, ?)", (hashlib.sha256(new).hexdigest(), hashlib.sha256(existing).hexdigest())).fetchone()[0] == 0


def test_cleanup_failure_does_not_mask_import_failure(client, monkeypatch, tmp_path):
    data = b"cleanup failure image"
    monkeypatch.setattr(data_port, "_decode_images", lambda _: [(1, "image/png", data)])
    monkeypatch.setattr(data_port.uploads, "upload_root", lambda: tmp_path)
    monkeypatch.setattr(data_port.repo, "_validate_character_references", lambda *args: (_ for _ in ()).throw(RuntimeError("original import failure")))
    import os
    real_unlink = os.unlink
    final_path = tmp_path / (hashlib.sha256(data).hexdigest() + ".png")
    def unlink(path, *args, **kwargs):
        if str(path) == str(final_path):
            raise PermissionError("cleanup failure")
        return real_unlink(path, *args, **kwargs)
    monkeypatch.setattr(os, "unlink", unlink)
    with pytest.raises(RuntimeError, match="original import failure"):
        client.post("/api/v1/data/import", json={"version": 2, "projects": [{"name": "failure"}]})
