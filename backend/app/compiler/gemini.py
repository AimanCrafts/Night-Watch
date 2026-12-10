"""Gemini (Google AI Studio, REST) backend for the rule compiler. Same interface as LLMClient.

The key comes from GEMINI_API_KEY and travels only in the x-goog-api-key header (never in a URL,
so it cannot leak into access logs). Only rule texts are ever sent: never memos or event data.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time

import httpx

from ..core.config import Settings
from .llm import LLMError
from .prompt import SYSTEM_PROMPT

log = logging.getLogger("nightwatch.llm")

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
_RETRYABLE = {429, 500, 502, 503, 504}
_QUOTA_PAUSE_S = 600.0  # then ask again, so turning on billing takes effect without a restart


def _error_message(response: httpx.Response) -> str:
    try:
        return str(response.json()["error"]["message"])[:300]
    except Exception:
        return response.text[:300]


def _daily_quota_gone(response: httpx.Response) -> bool:
    """A 429 about a per-day limit: retrying cannot help, so the fallback model should start at once."""
    if response.status_code != 429:
        return False
    try:
        details = response.json()["error"].get("details", [])
        return any("PerDay" in v.get("quotaId", "") for d in details for v in d.get("violations", []))
    except Exception:
        return False


class GeminiClient:
    def __init__(self, settings: Settings):
        key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not key:
            raise LLMError("GEMINI_API_KEY is not set")
        self._http = httpx.AsyncClient(
            base_url=BASE_URL,
            headers={"x-goog-api-key": key},
            timeout=httpx.Timeout(settings.llm_timeout_s, connect=5.0),
        )
        self._paused: dict[str, float] = {}  # model -> time.monotonic() until which its daily quota is gone
        self._system = {"parts": [{"text": SYSTEM_PROMPT}]}
        # LLM_EFFORT maps to Gemini's thinking level (low = faster; compiles must land within ~6 s).
        self._thinking = {"thinkingLevel": settings.llm_effort} if settings.llm_effort else None

    async def complete(self, model: str, messages: list[dict]) -> str:
        if time.monotonic() < self._paused.get(model, 0.0):
            raise LLMError(f"{model}: daily quota used up")
        body = {
            "systemInstruction": self._system,
            "contents": [
                {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                for m in messages
            ],
            # No temperature: Gemini 3.x models are tuned for the default and can loop when it is lowered.
            "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 8192},
        }
        if self._thinking:
            body["generationConfig"]["thinkingConfig"] = self._thinking
        response: httpx.Response | None = None
        for attempt in range(2):  # one quick retry on overload / rate limit, then the compiler falls back
            try:
                response = await self._http.post(f"/models/{model}:generateContent", json=body)
            except httpx.TimeoutException as exc:
                raise LLMError(f"{model}: timeout") from exc
            except httpx.HTTPError as exc:
                raise LLMError(f"{model}: connection error ({type(exc).__name__})") from exc
            if _daily_quota_gone(response):
                self._paused[model] = time.monotonic() + _QUOTA_PAUSE_S
                break
            if response.status_code in _RETRYABLE and attempt == 0:
                log.warning("llm model=%s HTTP %s, retrying once: %s", model, response.status_code,
                            _error_message(response)[:120])
                await asyncio.sleep(0.5)
                continue
            break
        assert response is not None
        if response.status_code != 200:
            raise LLMError(f"{model}: HTTP {response.status_code}: {_error_message(response)}")

        data = response.json()
        candidates = data.get("candidates") or []
        if not candidates:
            raise LLMError(f"{model}: no answer (prompt feedback: {data.get('promptFeedback')})")
        cand = candidates[0]
        parts = (cand.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if not text.strip():
            raise LLMError(f"{model}: empty answer (finishReason={cand.get('finishReason')})")
        usage = data.get("usageMetadata") or {}
        log.info("llm model=%s in=%s thoughts=%s out=%s finish=%s", model, usage.get("promptTokenCount"),
                 usage.get("thoughtsTokenCount", 0), usage.get("candidatesTokenCount"), cand.get("finishReason"))
        return text

    async def aclose(self) -> None:
        await self._http.aclose()
