import io
import json

import pytest

import forward_adapter
from forward_agent import LLMError


def invoke(monkeypatch, body):
    class Response(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *args): self.close()
    monkeypatch.setattr(forward_adapter.urllib.request, "urlopen", lambda *a, **k: Response(json.dumps(body).encode()))
    provider = forward_adapter._CompatProvider("https://example.invalid/v1", "test", 1)
    return provider._request({"model": "test"})


def test_reasoning_is_not_used_as_answer(monkeypatch):
    with pytest.raises(LLMError) as exc:
        invoke(monkeypatch, {"choices": [{"finish_reason": "length", "message": {"content": "", "reasoning_content": '{"secret": "not answer"}'}}]})
    assert exc.value.code == "UPSTREAM_INVALID_JSON"
    assert "finish_reason=length" in str(exc.value)
    assert "secret" not in str(exc.value)


def test_valid_content_takes_precedence_over_reasoning(monkeypatch):
    result = invoke(monkeypatch, {"choices": [{"finish_reason": "stop", "message": {"content": '```json\n{"ok": true}\n```', "reasoning_content": '{"wrong": true}'}}]})
    assert result == {"ok": True}


def test_malformed_response_does_not_leak_content(monkeypatch):
    with pytest.raises(LLMError) as exc:
        invoke(monkeypatch, {"choices": [{"message": {"content": "private invalid text"}}]})
    assert exc.value.code == "UPSTREAM_INVALID_JSON" and "private" not in str(exc.value)
