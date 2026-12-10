"""Compile orchestration with a fake LLM: racing the fallback, failing over, feedback retry."""
from __future__ import annotations

import asyncio
import json

from app.compiler.llm import LLMError
from app.compiler.service import CompilerService
from app.core.config import Settings

TEXT = ("If the account has made 3 or more MFS cash-outs in the 10 minutes before this one, and the amount is "
        "20000 Taka or more, hold it for the analysts as mule activity, and keep checking the rest.")
GOOD = {"when": {"all": [{"fact": "f.cashouts_10m", "op": "gte", "value": 3},
                         {"fact": "event.amount", "op": "gte", "value": 20000}]},
        "then": {"decision": "HOLD", "reason": "MULE_ACTIVITY", "freeze": False}, "stop": False}
BAD_NUMBER = json.loads(json.dumps(GOOD).replace("20000", "2000"))


class FakeLLM:
    """model -> list of (delay_s, answer-or-exception), consumed in order."""

    def __init__(self, script: dict[str, list]):
        self.script = {m: list(v) for m, v in script.items()}
        self.calls: list[tuple[str, int]] = []

    async def complete(self, model: str, messages: list[dict]) -> str:
        self.calls.append((model, len(messages)))
        delay, answer = self.script[model].pop(0)
        await asyncio.sleep(delay)
        if isinstance(answer, Exception):
            raise answer
        return json.dumps(answer) if isinstance(answer, dict) else answer


def make(script: dict, hedge: float = 0.05) -> tuple[CompilerService, FakeLLM]:
    settings = Settings(llm_model="primary", llm_fallback_model="backup", llm_hedge_s=hedge)
    llm = FakeLLM(script)
    return CompilerService(settings, llm), llm


async def test_fast_primary_wins_without_racing():
    svc, llm = make({"primary": [(0.0, GOOD)], "backup": []})
    compiled, model = await svc._compile_text(TEXT)
    assert compiled == GOOD and model == "primary"
    assert [c[0] for c in llm.calls] == ["primary"]


async def test_slow_primary_is_raced_by_fallback():
    svc, llm = make({"primary": [(5.0, GOOD)], "backup": [(0.01, GOOD)]})
    trace: list[dict] = []
    compiled, model = await asyncio.wait_for(svc._compile_text(TEXT, trace), timeout=1.0)
    assert compiled == GOOD and model == "backup"
    assert [t["step"] for t in trace] == ["race"]


async def test_primary_error_goes_straight_to_fallback():
    svc, llm = make({"primary": [(0.0, LLMError("primary: HTTP 503"))], "backup": [(0.0, GOOD)]}, hedge=10.0)
    compiled, model = await svc._compile_text(TEXT)
    assert compiled == GOOD and model == "backup"


async def test_feedback_retry_fixes_a_flawed_answer():
    svc, llm = make({"primary": [(0.0, BAD_NUMBER), (0.0, GOOD)], "backup": []}, hedge=0.0)
    trace: list[dict] = []
    compiled, model = await svc._compile_text(TEXT, trace)
    assert compiled == GOOD
    assert llm.calls[-1] == ("primary", 3)  # original question + flawed answer + feedback
    assert [t["step"] for t in trace] == ["primary", "feedback"]
    assert any("2000" in e for e in trace[0]["errors"])


async def test_best_effort_when_nothing_is_clean():
    svc, llm = make({"primary": [(0.0, BAD_NUMBER), (0.0, BAD_NUMBER)], "backup": []}, hedge=0.0)
    compiled, _ = await svc._compile_text(TEXT)
    assert compiled == BAD_NUMBER  # best effort beats no rule at all


async def test_total_failure_returns_none():
    svc, llm = make({"primary": [(0.0, LLMError("down"))], "backup": [(0.0, LLMError("down"))]})
    assert await svc._compile_text(TEXT) == (None, "")


async def test_try_compile_does_not_touch_cache():
    svc, llm = make({"primary": [(0.0, GOOD)], "backup": []})
    before = dict(svc.cache)
    result = await svc.try_compile(TEXT)
    assert result["compiled"] == GOOD and result["errors"] == [] and result["model"] == "primary"
    assert result["outcome"]["decision"] == "HOLD"
    assert svc.cache == before
