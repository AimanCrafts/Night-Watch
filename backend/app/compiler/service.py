"""Compile rule texts into {when, then, stop}: cache first, then the LLM, then verify.

* Compiled rules are cached by sha256(text) in memory and in Postgres (compile_cache),
  shared by every night. Identical texts compile once, even when requested concurrently.
* We never answer 422: SESSION_START / RULES_UPDATE wait up to COMPILE_WAIT_S, then ACK.
  A compile that is still running keeps going in the background; the next money event
  waits for it (bounded by its own 8 s budget).
* A rule that could not be compiled never matches, and is retried later (with backoff).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Awaitable, Callable

from ..core.config import Settings
from ..engine.rules import Ruleset, RuleSpec, text_hash
from .llm import LLMClient, LLMError
from .outcome import Outcome, parse_outcome
from .prompt import feedback_message, user_message
from .seed import SEED_RULES
from .verify import verify

log = logging.getLogger("nightwatch.compiler")

PersistFn = Callable[[str, str, dict, str], Awaitable[None]]
_RETRY_BACKOFF_S = 30.0


def extract_json(raw: str) -> dict | None:
    """The first JSON object in the model's answer (tolerates a stray code fence)."""
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        obj = json.loads(raw[start:end + 1])
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def normalize(obj: dict, outcome: Outcome) -> dict:
    """Shape the LLM's object into a compiled rule; the regex outcome wins where it is certain."""
    then = obj.get("then") if isinstance(obj.get("then"), dict) else {}
    decision = outcome.decision or then.get("decision")
    reason = outcome.reason or then.get("reason")
    stop = outcome.stop if outcome.stop is not None else obj.get("stop")
    when = obj.get("when")
    return {
        # A missing condition must never match everything.
        "when": when if isinstance(when, dict) else {"any": []},
        "then": {
            "decision": decision,
            "reason": reason,
            "freeze": bool(outcome.freeze) and decision == "DECLINE",
        },
        "stop": stop if isinstance(stop, bool) else False,
    }


class CompilerService:
    def __init__(self, settings: Settings, llm: LLMClient | None, persist: PersistFn | None = None):
        self._settings = settings
        self._llm = llm
        self._persist = persist
        self.cache: dict[str, dict] = {text_hash(t): c for t, c in SEED_RULES.items()}
        # Inspection only (console): where each translation came from and how it was made.
        self.meta: dict[str, dict] = {
            text_hash(t): {"text": t, "source": "seed", "model": None, "at": time.time(), "trace": []}
            for t in SEED_RULES
        }
        self._inflight: dict[str, asyncio.Task] = {}
        self._inflight_text: dict[str, str] = {}
        self._failed_at: dict[str, float] = {}
        self._sem: asyncio.Semaphore | None = None

    @property
    def has_llm(self) -> bool:
        return self._llm is not None

    # ---------------------------------------------------------------- cache

    def register(self, text: str, compiled: dict) -> None:
        h = text_hash(text)
        self.cache[h] = compiled
        self.meta[h] = {"text": text, "source": "registered", "model": None, "at": time.time(), "trace": []}

    def load(self, entries: dict[str, dict]) -> None:
        """Translations saved by an earlier run: hash -> {compiled, text, model, at}."""
        for h, e in entries.items():
            self.cache[h] = e["compiled"]
            self.meta.setdefault(h, {"text": e["text"], "source": "db", "model": e["model"], "at": e["at"], "trace": []})

    def snapshot(self) -> dict:
        """Everything the console shows about the compiler. Read-only."""
        now = asyncio.get_running_loop().time()
        entries = []
        for h, m in self.meta.items():
            entries.append({"hash": h, "text": m.get("text"), "source": m.get("source"), "model": m.get("model"),
                            "at": m.get("at"), "compiled": self.cache.get(h), "trace": m.get("trace", [])})
        entries.sort(key=lambda e: e["at"] or 0, reverse=True)
        return {
            "entries": entries,
            "inflight": [{"hash": h, "text": self._inflight_text.get(h)} for h in self._inflight],
            "failed": [{"hash": h, "text": (self.meta.get(h) or {}).get("text"), "seconds_ago": round(now - t, 1)}
                       for h, t in self._failed_at.items()],
        }

    async def try_compile(self, text: str) -> dict:
        """Console test box: compile with the LLM now, without touching the cache."""
        if self._llm is None:
            raise LLMError("no LLM configured")
        trace: list[dict] = []
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        compiled, model = await self._compile_text(text, trace)
        outcome = parse_outcome(text)
        return {
            "compiled": compiled,
            "model": model or None,
            "errors": verify(text, compiled, outcome) if compiled is not None else ["no usable answer"],
            "outcome": {"decision": outcome.decision, "reason": outcome.reason, "freeze": outcome.freeze,
                        "stop": outcome.stop},
            "ms": round((loop.time() - t0) * 1000),
            "trace": trace,
            "cached": self.cache.get(text_hash(text)),
        }

    # ---------------------------------------------------------------- rulesets

    def prepare(self, ruleset: Ruleset) -> None:
        """Attach cached compilations, start compiles for the rest. Never blocks."""
        for rule in ruleset.rules:
            if rule.enabled:
                self._attach(rule)

    async def wait(self, ruleset: Ruleset | None, deadline: float) -> None:
        """Wait (until loop-time `deadline`) for this ruleset's enabled rules to compile."""
        if ruleset is None:
            return
        loop = asyncio.get_running_loop()
        for rule in ruleset.rules:
            if rule.enabled and rule.compiled is None:
                self._resolve(rule)
                if rule.compiled is None and rule.pending is None:
                    self._attach(rule)  # earlier attempt failed: try again (with backoff)
        tasks = [r.pending for r in ruleset.rules if r.enabled and r.compiled is None and r.pending is not None]
        timeout = deadline - loop.time()
        if tasks and timeout > 0:
            await asyncio.wait(tasks, timeout=timeout)
        for rule in ruleset.rules:
            if rule.enabled and rule.compiled is None:
                self._resolve(rule)
                if rule.compiled is None:
                    log.warning("rule %s still not compiled; it cannot match yet", rule.id)

    def _attach(self, rule: RuleSpec) -> None:
        cached = self.cache.get(rule.text_hash)
        if cached is not None:
            rule.compiled = cached
            return
        if self._llm is None:
            log.error("no LLM configured and rule %s is not in the compile cache", rule.id)
            return
        loop = asyncio.get_running_loop()
        failed = self._failed_at.get(rule.text_hash)
        if failed is not None and loop.time() - failed < _RETRY_BACKOFF_S:
            return
        task = self._inflight.get(rule.text_hash)
        if task is None:
            task = loop.create_task(self._compile(rule.text_hash, rule.text))
            self._inflight[rule.text_hash] = task
            self._inflight_text[rule.text_hash] = rule.text
        rule.pending = task

    @staticmethod
    def _resolve(rule: RuleSpec) -> None:
        task = rule.pending
        if task is None or not task.done():
            return
        rule.pending = None
        if not task.cancelled() and task.exception() is None:
            rule.compiled = task.result()

    # ---------------------------------------------------------------- compiling

    async def _compile(self, h: str, text: str) -> dict | None:
        loop = asyncio.get_running_loop()
        if self._sem is None:
            self._sem = asyncio.Semaphore(self._settings.llm_concurrency)
        trace: list[dict] = []
        try:
            async with self._sem:
                compiled, model = await self._compile_text(text, trace)
        except Exception:
            log.exception("compile crashed")
            compiled, model = None, ""
        finally:
            self._inflight.pop(h, None)
            self._inflight_text.pop(h, None)
        self.meta[h] = {"text": text, "source": "llm", "model": model or None, "at": time.time(), "trace": trace}
        if compiled is None:
            self._failed_at[h] = loop.time()
            return None
        self._failed_at.pop(h, None)
        self.cache[h] = compiled
        if self._persist is not None:
            try:
                await self._persist(h, text, compiled, model)
            except Exception:
                log.exception("could not persist compiled rule")
        return compiled

    async def _attempt(self, model: str, messages: list[dict], text: str,
                       outcome: Outcome) -> tuple[dict | None, list[str], str]:
        raw = await self._llm.complete(model, messages)
        obj = extract_json(raw)
        if obj is None:
            return None, ["the answer was not a single JSON object"], raw
        compiled = normalize(obj, outcome)
        return compiled, verify(text, compiled, outcome), raw

    async def _compile_text(self, text: str, trace: list[dict] | None = None) -> tuple[dict | None, str]:
        """Primary model, raced by the fallback model when the primary is slow (LLM_HEDGE_S) or fails;
        then one feedback retry on the best flawed answer; then best effort (fewest verifier issues)."""
        trace = [] if trace is None else trace
        outcome = parse_outcome(text)
        loop = asyncio.get_running_loop()
        primary, fallback = self._settings.llm_model, self._settings.llm_fallback_model
        hedge_s = self._settings.llm_hedge_s
        first = [{"role": "user", "content": user_message(text)}]
        flawed: list[tuple[str, dict | None, list[str], str]] = []

        async def run(model: str, messages: list[dict], step: str):
            t0 = loop.time()
            try:
                compiled, errors, raw = await self._attempt(model, messages, text, outcome)
            except LLMError as exc:
                trace.append({"step": step, "model": model, "ms": round((loop.time() - t0) * 1000),
                              "ok": False, "errors": [str(exc)]})
                raise
            trace.append({"step": step, "model": model, "ms": round((loop.time() - t0) * 1000),
                          "ok": compiled is not None and not errors, "errors": errors})
            return model, compiled, errors, raw

        tasks: set[asyncio.Task] = {loop.create_task(run(primary, first, "primary"))}
        raced = fallback is None  # True once the fallback has been started (or there is none)
        try:
            while tasks:
                timeout = hedge_s if (not raced and hedge_s > 0) else None
                done, tasks = await asyncio.wait(tasks, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
                if not done:  # the primary is slow: race the fallback model
                    raced = True
                    tasks.add(loop.create_task(run(fallback, first, "race")))
                    continue
                for task in done:
                    try:
                        model, compiled, errors, raw = task.result()
                    except LLMError as exc:
                        log.warning("compile attempt failed: %s", exc)
                        if not raced:  # failed fast: go straight to the fallback model
                            raced = True
                            tasks.add(loop.create_task(run(fallback, first, "fallback")))
                        continue
                    if compiled is not None and not errors:
                        return compiled, model
                    log.warning("compile check failed (%s): %s", model, "; ".join(errors))
                    flawed.append((model, compiled, errors, raw))
        finally:
            for task in tasks:
                task.cancel()

        if flawed:  # one retry, telling the model exactly what the deterministic check found
            flawed.sort(key=lambda a: (a[1] is None, len(a[2])))
            model, _, errors, raw = flawed[0]
            messages = first + [{"role": "assistant", "content": raw},
                                {"role": "user", "content": feedback_message(errors)}]
            try:
                model, compiled, errors, raw = await run(model, messages, "feedback")
                if compiled is not None and not errors:
                    return compiled, model
                flawed.append((model, compiled, errors, raw))
            except LLMError as exc:
                log.warning("compile retry failed: %s", exc)

        usable = [a for a in flawed if a[1] is not None]
        if usable:
            model, compiled, errors, _ = min(usable, key=lambda a: len(a[2]))
            log.warning("using best-effort compile with %d unresolved issue(s)", len(errors))
            return compiled, model
        return None, ""
