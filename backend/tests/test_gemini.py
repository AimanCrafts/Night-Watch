"""The Gemini client's handling of rate limits. No network: httpx answers from a stub."""
from __future__ import annotations

import httpx
import pytest

from app.compiler.gemini import BASE_URL, GeminiClient
from app.compiler.llm import LLMError
from app.core.config import Settings

OK = {"candidates": [{"content": {"parts": [{"text": "{}"}]}, "finishReason": "STOP"}]}
ASK = [{"role": "user", "content": "a rule"}]


def quota_error(quota_id: str) -> dict:
    return {"error": {"message": "quota", "details": [{"violations": [{"quotaId": quota_id}]}, {"retryDelay": "9s"}]}}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    return GeminiClient(Settings(llm_provider="gemini"))


def stub(client, *answers):
    """Serves `answers` in order and returns the list of models that were called."""
    calls, queue = [], list(answers)

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path.rsplit("/", 1)[1].split(":")[0])
        status, body = queue.pop(0)
        return httpx.Response(status, json=body)

    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=BASE_URL)
    return calls


async def test_daily_quota_fails_at_once_and_is_remembered(client):
    calls = stub(client, (429, quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier")), (200, OK))
    with pytest.raises(LLMError):
        await client.complete("primary", ASK)
    with pytest.raises(LLMError, match="daily quota"):
        await client.complete("primary", ASK)
    assert calls == ["primary"]                       # no pointless retry, and no second call
    assert await client.complete("backup", ASK) == "{}"  # other models are not affected


async def test_per_minute_limit_still_gets_one_retry(client):
    calls = stub(client, (429, quota_error("GenerateRequestsPerMinutePerProjectPerModel-FreeTier")), (200, OK))
    assert await client.complete("primary", ASK) == "{}"
    assert calls == ["primary", "primary"]


async def test_paused_model_is_tried_again_later(client):
    stub(client, (429, quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier")), (200, OK))
    with pytest.raises(LLMError):
        await client.complete("primary", ASK)
    client._paused["primary"] = 0.0                   # the pause has run out
    assert await client.complete("primary", ASK) == "{}"
