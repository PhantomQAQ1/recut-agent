"""Origin validation must not trust client-controlled proxy headers."""
from dataclasses import replace

import pytest
from fastapi import HTTPException
from starlette.requests import Request

import deps


def request(method="POST", scheme="http", headers=None):
    return Request({"type": "http", "method": method, "scheme": scheme,
                    "server": ("testserver", 80), "path": "/", "query_string": b"",
                    "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]})


def test_untrusted_forwarded_headers_cannot_authorize_origin():
    req = request(headers={"host": "testserver", "origin": "https://evil.example",
                           "x-forwarded-host": "evil.example", "x-forwarded-proto": "https"})
    with pytest.raises(HTTPException) as exc:
        deps.verify_origin(req)
    assert exc.value.status_code == 403


def test_forwarded_proto_already_applied_by_server_cannot_authorize_origin():
    req = request(scheme="https", headers={"host": "testserver", "origin": "https://testserver",
                                           "x-forwarded-proto": "https"})
    with pytest.raises(HTTPException) as exc:
        deps.verify_origin(req)
    assert exc.value.status_code == 403


def test_configured_public_origin_works_behind_proxy(monkeypatch):
    monkeypatch.setattr(deps, "settings", replace(deps.settings, allowed_origins=("https://demo.ms.show",)))
    deps.verify_origin(request(headers={"host": "internal", "origin": "https://demo.ms.show",
                                        "x-forwarded-host": "demo.ms.show", "x-forwarded-proto": "https"}))


def test_direct_same_origin_and_legacy_exemptions():
    deps.verify_origin(request(headers={"host": "testserver", "origin": "http://testserver"}))
    deps.verify_origin(request(headers={"host": "testserver"}))
    deps.verify_origin(request(method="GET", headers={"origin": "https://evil.example"}))
