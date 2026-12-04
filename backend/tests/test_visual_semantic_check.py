import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

import visual_semantic_check as check
from deps import require_user
from errors import UpstreamError


class FakeClient:
    def __init__(self, content):
        self.content = content
        self.kwargs = None
        self.chat = SimpleNamespace(completions=self)

    async def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))])


def payload():
    return check.CheckRequest(prompt="女子向左走", runwayPrompt="A woman walks right")


def model_output(**updates):
    item = {"category": "action", "difference": "方向不同", "evidence_zh": "向左走", "evidence_en": "walks right", "suggestion": "人工确认方向", "uncertainty": "可能是视角差异"}
    item.update(updates)
    return json.dumps({"differences": [item], "uncertainty": "模型判断需人工复核"}, ensure_ascii=False)


def test_check_returns_evidence_without_mutation():
    request = payload()
    client = FakeClient(model_output())
    result = asyncio.run(check.check_visual_semantics(request, client=client))
    assert result.differences[0].evidence_zh == "向左走"
    assert result.differences[0].suggestion == "人工确认方向"
    assert request.prompt == "女子向左走"
    assert client.kwargs["response_format"] == {"type": "json_object"}
    assert json.loads(client.kwargs["messages"][1]["content"]) == request.model_dump()


@pytest.mark.parametrize("output", ["not json", model_output(evidence_zh="编造"), model_output(evidence_zh="", evidence_en=""), model_output(category="unknown")])
def test_invalid_model_output_fails_closed(output):
    with pytest.raises(UpstreamError):
        asyncio.run(check.check_visual_semantics(payload(), client=FakeClient(output)))


def test_empty_and_oversized_inputs_rejected():
    for text in (" ", "x" * 4001):
        with pytest.raises(ValidationError):
            check.CheckRequest(prompt=text, runwayPrompt="a")


def test_router_requires_authentication():
    app = FastAPI()
    app.include_router(check.router)
    # Explicitly use an HTTP exception in this isolated application; the real app
    # installs the application's AuthenticationRequired exception handler.
    from fastapi import HTTPException
    def deny():
        raise HTTPException(status_code=401)
    app.dependency_overrides[require_user] = deny
    response = TestClient(app).post("/api/v1/storyboard/visual-semantic-check", json=payload().model_dump())
    assert response.status_code == 401
