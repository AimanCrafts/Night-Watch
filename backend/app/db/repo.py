"""The journal. ALL SQL lives in this file and uses only $n parameters (never f-strings).

`NullStore` runs the engine purely in memory (local dev, tests, or no DATABASE_URL).
`PgStore` writes each processed event in one round trip via nw_apply(jsonb).
Journal failures are logged and never block an answer: availability first.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from ..engine.ledger import Effects, NightState, ledger_legs, post_balances
from ..engine.model import Event

log = logging.getLogger("nightwatch.db")


class Store:
    """In-memory only: every write is a no-op."""

    enabled = False

    async def record(self, state: NightState, ev: Event, eff: Effects) -> None:
        return None

    def record_given_up(self, session_id: str, seqs: list[int]) -> None:
        return None

    async def save_compile(self, text_hash: str, text: str, compiled: dict, model: str) -> None:
        return None

    async def load_compile_cache(self) -> dict[str, dict]:
        return {}

    async def load_journal(self, days: int) -> list[dict]:
        return []

    async def close(self) -> None:
        return None


NullStore = Store


def _ruleset_doc(eff: Effects) -> dict | None:
    rs = eff.ruleset
    if rs is None:
        return None
    return {
        "version": rs.version,
        "default_decision": rs.default_decision,
        "default_reason": rs.default_reason,
        "compiled_ok": all(r.compiled is not None for r in rs.rules if r.enabled),
        "rules": [
            {"id": r.id, "priority": r.priority, "enabled": r.enabled, "text": r.text,
             "text_hash": r.text_hash, "compiled": r.compiled}
            for r in rs.rules
        ],
    }


def build_doc(state: NightState, ev: Event, eff: Effects) -> dict[str, Any]:
    """Everything one event changes, for nw_apply(). Computed before memory is updated."""
    doc: dict[str, Any] = {
        "session_id": ev.session_id,
        "seq": ev.seq,
        "status": "PROCESSED",
        "type": ev.type,
        "ts": ev.raw["ts"],
        "payload": ev.raw,
        "payload_hash": ev.fingerprint,
        "http_status": eff.status,
        # As text: a jsonb document would reorder the keys, and a duplicate must get the exact answer.
        "body": json.dumps(eff.body),
        "ledger": ledger_legs(ev.session_id, ev.seq, eff),
        "balances": [{"account_id": k, "available": v} for k, v in post_balances(state, eff).items()],
        "freeze": eff.freeze,
        "fraud_payee": eff.fraud_payee,
        "ended": eff.ended,
    }
    if ev.type == "SESSION_START":
        cfg = ev.raw["config"]
        doc["session"] = {
            "night_start": cfg["night_start"],
            "night_end": cfg["night_end"],
            "hold_cap": cfg["hold_capacity_per_hour"],
            "gap_timeout_ms": cfg["gap_timeout_ms"],
        }
        doc["accounts"] = cfg["accounts"]
    if isinstance(ev.raw.get("customer"), dict):
        doc["customer"] = ev.raw["customer"]
    if eff.new_hold is not None:
        h = eff.new_hold
        doc["hold_new"] = {"account_id": h.account_id, "amount": h.amount, "receiver": h.receiver,
                           "bucket": h.bucket, "cap": state.hold_cap}
    if eff.resolve_hold is not None:
        doc["hold_resolve"] = {"seq": eff.resolve_hold[0], "status": eff.resolve_hold[1]}
    ruleset = _ruleset_doc(eff)
    if ruleset is not None:
        doc["ruleset"] = ruleset
    return doc


class PgStore(Store):
    enabled = True

    def __init__(self, pool):
        import asyncpg  # imported lazily so the engine runs without it

        self._pool = pool
        self._retryable = (
            asyncpg.DeadlockDetectedError,
            asyncpg.SerializationError,
            asyncpg.LockNotAvailableError,
        )
        self._background: set[asyncio.Task] = set()

    async def _apply(self, doc: dict) -> None:
        for attempt in range(3):
            try:
                async with self._pool.acquire() as conn:
                    await conn.execute("SELECT nw_apply($1::jsonb)", doc)
                return
            except self._retryable:
                await asyncio.sleep(0.02 * 2 ** attempt)
            except Exception:
                log.exception("journal write failed session=%s seq=%s", doc.get("session_id"), doc.get("seq"))
                return
        log.error("journal write gave up after retries session=%s seq=%s", doc.get("session_id"), doc.get("seq"))

    async def record(self, state: NightState, ev: Event, eff: Effects) -> None:
        await self._apply(build_doc(state, ev, eff))

    def record_given_up(self, session_id: str, seqs: list[int]) -> None:
        if len(seqs) > 1000:  # absurd gap: recovery derives next_seq from the max seq anyway
            seqs = seqs[-1000:]

        async def write() -> None:
            for seq in seqs:
                await self._apply({"session_id": session_id, "seq": seq, "status": "GIVEN_UP"})

        task = asyncio.get_running_loop().create_task(write())
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def save_compile(self, text_hash: str, text: str, compiled: dict, model: str) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO compile_cache (text_hash, text, compiled, model) VALUES ($1, $2, $3::jsonb, $4) "
                "ON CONFLICT (text_hash) DO NOTHING",
                text_hash, text, compiled, model,
            )

    async def load_compile_cache(self) -> dict[str, dict]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT text_hash, text, compiled, model, extract(epoch FROM created_at)::float8 AS at "
                "FROM compile_cache"
            )
        return {r["text_hash"]: dict(r) for r in rows}

    async def load_journal(self, days: int) -> list[dict]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT e.session_id, e.seq, e.status::text AS status, e.payload, e.payload_hash, "
                "       r.http_status, r.body, extract(epoch FROM s.created_at)::float8 AS created_at "
                "FROM events e "
                "JOIN sessions s ON s.session_id = e.session_id "
                "LEFT JOIN responses r ON r.session_id = e.session_id AND r.seq = e.seq "
                "WHERE s.created_at > now() - make_interval(days => $1) "
                "ORDER BY e.session_id, e.seq",
                days,
            )
        return [dict(r) for r in rows]

    async def close(self) -> None:
        if self._background:
            await asyncio.wait(self._background, timeout=5)
        await self._pool.close()
