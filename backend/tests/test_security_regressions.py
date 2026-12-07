"""Regression coverage for project writes, CSV and long video sampling."""
import csv
import io
import re
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import exports
import main
import media
import repositories as repo
import security


@pytest.fixture
def client():
    email = 'regression-security@example.com'
    with TestClient(main.app) as client:
        if repo.get_user_by_email(email) is None:
            repo.create_user(email=email, password_hash=security.hash_password('correct-horse-battery'), display_name='test')
        assert client.post('/api/v1/auth/login', json={'email': email, 'password': 'correct-horse-battery'}).status_code == 200
        yield client


def test_project_names_and_origin(client):
    base = '/api/v1/projects'
    assert client.post(base, json={'name': ' \t '}).status_code == 422
    project = client.post(base, json={'name': '  hello  '}).json()
    assert project['name'] == 'hello'
    url = f"{base}/{project['id']}"
    assert client.put(url, json={'name': ' \n '}).status_code == 422
    for method, target, kwargs in [('post', base, {'json': {'name': 'bad'}}), ('put', url, {'json': {'name': 'bad'}}), ('delete', url, {})]:
        assert getattr(client, method)(target, headers={'Origin': 'https://evil.example'}, **kwargs).status_code == 403
    assert client.get(url).json()['name'] == 'hello'
    assert client.put(url, json={'name': ' ok '}, headers={'Origin': 'http://testserver'}).json()['name'] == 'ok'


def test_csv_formula_cells():
    shots = [{'title': '=1+1', 'prompt': ' \t+cmd', 'runwayPrompt': '@evil', 'description': '\tvalue', 'scene': 'normal, "quoted"', 'lens': '-2'}]
    rows = list(csv.reader(io.StringIO(exports._shots_csv(shots).lstrip('\ufeff'))))
    assert rows[1][1] == "'=1+1"
    assert rows[1][4] == "'-2"
    assert rows[1][6] == "'\tvalue"
    assert rows[1][7] == "' \t+cmd"
    assert rows[1][8] == "'@evil"
    assert rows[1][10] == 'normal, "quoted"'


def test_long_video_sampling_covers_duration(tmp_path):
    upload = media.SavedUpload(tmp_path / 'video.mp4', 'video/mp4', True, 1)
    def fake_run(command, **kwargs):
        interval = float(re.search(r'fps=1/([0-9.]+)', command[command.index('-vf') + 1]).group(1))
        assert interval >= 600 / media.settings.max_frames
        assert interval > 30
        (media.Path(command[-1]).parent / 'frame-01.jpg').write_bytes(b'frame')
    with patch.object(media, 'ffmpeg_exe', return_value='ffmpeg'), patch.object(media, 'probe_duration', return_value=600), patch.object(media.subprocess, 'run', side_effect=fake_run):
        assert media.extract_keyframes(upload) == [b'frame']
