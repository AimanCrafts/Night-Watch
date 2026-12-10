"""Claude API client for the rule compiler.

Credentials are resolved by the Anthropic SDK (ANTHROPIC_API_KEY, or an `ant auth login`
profile). Only rule texts are ever sent: never memos, names or any other event data.
"""
from __future__ import annotations

import logging

import anthropic

from ..core.config import Settings
from .prompt import SYSTEM_PROMPT

log = logging.getLogger("nightwatch.llm")

# Models that accept the server-side refusal fallback (`fallbacks: "default"`).
_FALLBACK_CAPABLE = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1", "claude-opus-5")


class LLMError(Exception):
    pass


class LLMClient:
    def __init__(self, settings: Settings):
        # One SDK retry; the compiler itself moves on to the fallback model after that.
        self._client = anthropic.AsyncAnthropic(timeout=settings.llm_timeout_s, max_retries=1)
        self._effort = settings.llm_effort
        self._system = [{
            "type": "text",
            "text": SYSTEM_PROMPT,
            # Frozen prompt; 1h TTL because grader nights arrive in bursts over 48 hours.
            "cache_control": {"type": "ephemeral", "ttl": "1h"},
        }]

    async def complete(self, model: str, messages: list[dict]) -> str:
        kwargs: dict = {
            "model": model,
            "max_tokens": 8000,
            "system": self._system,
            "messages": messages,
            "output_config": {"effort": self._effort},
        }
        if model in _FALLBACK_CAPABLE:
            kwargs["betas"] = ["server-side-fallback-2026-07-01"]
            kwargs["fallbacks"] = "default"
        try:
            response = await self._client.beta.messages.create(**kwargs)
        except anthropic.APITimeoutError as exc:
            raise LLMError(f"{model}: timeout") from exc
        except anthropic.RateLimitError as exc:
            raise LLMError(f"{model}: rate limited") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"{model}: HTTP {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError(f"{model}: connection error") from exc

        if response.stop_reason == "refusal":
            raise LLMError(f"{model}: refused")
        text = "".join(block.text for block in response.content if block.type == "text")
        if not text.strip():
            raise LLMError(f"{model}: empty answer (stop_reason={response.stop_reason})")
        usage = response.usage
        log.info("llm model=%s in=%s cached=%s out=%s", response.model, usage.input_tokens,
                 usage.cache_read_input_tokens, usage.output_tokens)
        return text
