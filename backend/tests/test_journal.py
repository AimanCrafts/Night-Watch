"""Restart recovery: a night rebuilt from its journal must carry on exactly where it stopped.

The first tests need no database. The last ones run the real SQL and are skipped unless
TEST_DATABASE_URL points at a scratch Postgres, e.g. postgresql://localhost/nightwatch_test
"""
from __future__ import annotations

import json
import os
import uuid

import pytest

from app.compiler.service import CompilerService
from app.core.config import Settings
from app.db.pool import open_store
from app.db.recovery import recover
from app.db.repo import Store, build_doc
from app.devtools.replay import replay, report, with_session
from app.engine.service import Engine

from .conftest import make_engine
from .helpers import ALWAYS, Night, compiled

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
needs_postgres = pytest.mark.skipif(not TEST_DATABASE_URL, reason="set TEST_DATABASE_URL to run")


class RecordingStore(Store):
    """Keeps the rows Postgres would hold, after the same JSON round trip."""

    enabled = True

    def __init__(self):
        self.rows: dict[tuple[str, int], dict] = {}

    async def record(self, state, ev, eff) -> None:
        doc = json.loads(json.dumps(build_doc(state, ev, eff)))
        self.rows[(ev.session_id, ev.seq)] = {
            "session_id": ev.session_id, "seq": ev.seq, "status": "PROCESSED", "payload": doc["payload"],
            "payload_hash": doc["payload_hash"], "http_status": doc["http_status"],
            "body": json.loads(doc["body"]), "created_at": 1_700_000_000.0,
        }

    def record_given_up(self, session_id, seqs) -> None:
        for seq in seqs:
            self.rows[(session_id, seq)] = {"session_id": session_id, "seq": seq, "status": "GIVEN_UP",
                                            "payload": None, "payload_hash": None, "http_status": None,
                                            "body": None, "created_at": 1_700_000_000.0}

    async def load_journal(self, days):
        return [self.rows[k] for k in sorted(self.rows)]


def engine_with(store, database_url=None) -> Engine:
    settings = Settings(llm_enabled=False, database_url=database_url)
    return Engine(settings, CompilerService(settings, None), store)


def sender(engine):
    async def send(event: dict):
        return await engine.handle(json.dumps(event).encode())
    return send


def exact(outcomes) -> list[str]:
    """Answers as text, so a change in key order counts as a difference."""
    return [json.dumps(o.body) for o in outcomes]


def money(engine, sid) -> dict:
    st = engine.nights[sid].state
    return {
        "balances": {k: (a.available, a.frozen_at_seq) for k, a in st.accounts.items()},
        "holds": {k: (h.amount, h.status, h.resolved_by) for k, h in st.holds.items()},
        "hold_used": dict(st.hold_used),
        "fraud_payees": set(st.fraud_payees),
        "decisions": dict(st.decisions),
        "ended": st.ended,
    }


def test_body_is_journaled_as_text_so_key_order_survives(engine):
    """JSONB sorts keys. `facts` and the body itself must come back in the order they were first sent."""
    import asyncio

    async def go():
        night = Night(engine)
        await night.start([night.rule("R-1", compiled(ALWAYS, "HOLD", "MULE_ACTIVITY"))])
        docs = []

        class Spy(Store):
            async def record(self, state, ev, eff):
                docs.append((build_doc(state, ev, eff), eff.body))

        engine.store = Spy()
        await night.send(night.transfer(1, 500))
        return docs

    (doc, body), = asyncio.run(go())
    assert isinstance(doc["body"], str)
    assert list(json.loads(doc["body"])) == list(body)
    assert json.loads(doc["body"]) == body


async def test_restart_gives_byte_identical_answers(night0):
    store = RecordingStore()
    before = engine_with(store)
    first = await replay(night0, sender(before))

    after = engine_with(store)
    await recover(after)
    again = await replay(night0, sender(after))

    assert exact(again) == exact(first)
    assert all(not o.problems for o in again), report(again)
    assert money(after, "S-014") == money(before, "S-014")


async def test_restart_mid_night_keeps_money_holds_and_freezes():
    store = RecordingStore()
    before = engine_with(store)
    hold = compiled({"fact": "event.amount", "op": "gte", "value": 5000}, "HOLD", "MULE_ACTIVITY")
    freeze = compiled({"fact": "event.amount", "op": "gte", "value": 50000}, "DECLINE", "ACCOUNT_TAKEOVER",
                      freeze=True, stop=True)
    night = Night(before, sid="S-mid", accounts={"A-1": 100000, "A-2": 200000}, hold_cap=2)
    rules = [night.rule("R-F", freeze, priority=1), night.rule("R-H", hold, priority=2)]
    await night.start(rules)
    await night.send(night.transfer(1, 1000))                     # approve
    await night.send(night.transfer(2, 6000, payee="X-bad"))      # hold, seq 3
    await night.send(night.transfer(3, 7000))                     # hold, seq 4
    await night.send(night.verdict(4, 3, "FRAUD"))                # released, X-bad listed
    await night.send(night.salary(5, 30000, "A-2"))
    await night.send(night.transfer(6, 60000, account="A-2"))     # decline + freeze A-2

    after = engine_with(store)
    for rule, comp in zip(rules, (freeze, hold)):
        after.compiler.register(rule["text"], comp)
    await recover(after)
    assert money(after, "S-mid") == money(before, "S-mid")
    assert after.nights["S-mid"].next_seq == before.nights["S-mid"].next_seq

    # and both engines go on to decide the same things
    for event in (night.transfer(7, 100, account="A-2"), night.verdict(8, 4, "LEGIT"), night.transfer(9, 8000)):
        assert json.dumps(await sender(after)(event)) == json.dumps(await sender(before)(event))
    assert money(after, "S-mid") == money(before, "S-mid")


async def test_restart_remembers_given_up_seqs():
    store = RecordingStore()
    before = engine_with(store)
    night = Night(before, sid="S-gap", gap_ms=50)
    await night.start()
    missing = night.transfer(1, 100)                              # seq 2, not sent yet
    assert (await night.send(night.transfer(2, 100)))[0] == 200   # seq 3: answered once the gap timer gives up on 2

    after = engine_with(store)
    await recover(after)
    assert await sender(after)(missing) == (409, {"error": "STALE_SEQ"})
    assert after.nights["S-gap"].given_up == [2]


async def test_restored_night_keeps_its_start_time(night0):
    store = RecordingStore()
    await replay(night0, sender(engine_with(store)))
    after = engine_with(store)
    await recover(after)
    assert after.nights["S-014"].created_at == 1_700_000_000.0


def test_saved_translations_keep_their_text():
    compiler = make_engine().compiler
    rule = compiled(ALWAYS, "HOLD", "MULE_ACTIVITY")
    compiler.load({"abc": {"text_hash": "abc", "text": "hold everything", "compiled": rule, "model": "m-1", "at": 5.0}})
    assert compiler.cache["abc"] == rule
    assert compiler.meta["abc"] == {"text": "hold everything", "source": "db", "model": "m-1", "at": 5.0, "trace": []}


# ------------------------------------------------------------------ real Postgres

@pytest.fixture
async def open_engine():
    """Opens engines on the test database, like restarts; removes the sessions it was told about."""
    stores, sessions = [], []

    async def open_(sid: str) -> Engine:
        settings = Settings(llm_enabled=False, database_url=TEST_DATABASE_URL)
        store = await open_store(settings)
        stores.append(store)
        sessions.append(sid)
        engine = engine_with(store, TEST_DATABASE_URL)
        await recover(engine)
        return engine

    yield open_
    async with stores[-1]._pool.acquire() as conn:
        await conn.execute("DELETE FROM ledger_entries WHERE session_id = ANY($1)", sessions)
        await conn.execute("DELETE FROM sessions WHERE session_id = ANY($1)", sessions)
    for store in stores:
        await store.close()


@needs_postgres
async def test_postgres_restart_gives_byte_identical_answers(night0, open_engine):
    sid = f"S-test-{uuid.uuid4().hex[:8]}"
    night = with_session(night0, sid)
    before = await open_engine(sid)
    first = await replay(night, sender(before))
    after = await open_engine(sid)
    again = await replay(night, sender(after))
    assert exact(again) == exact(first)
    assert all(not o.problems for o in again), report(again)
    assert money(after, sid) == money(before, sid)


@needs_postgres
async def test_postgres_ledger_reconciles(open_engine):
    sid = f"S-test-{uuid.uuid4().hex[:8]}"
    engine = await open_engine(sid)
    night = Night(engine, sid=sid, accounts={"A-1": 100000, "A-2": 5000})
    await night.start([night.rule("R-H", compiled({"fact": "event.amount", "op": "gte", "value": 5000},
                                                  "HOLD", "MULE_ACTIVITY"))])
    await night.send(night.transfer(1, 1000, payee="A-2", rail="INTERNAL"))
    await night.send(night.transfer(2, 6000, payee="A-2", rail="INTERNAL"))   # hold, seq 3
    await night.send(night.transfer(3, 7000))                                 # hold, seq 4
    await night.send(night.verdict(4, 3, "LEGIT"))
    await night.send(night.verdict(5, 4, "FRAUD"))
    await night.send(night.salary(6, 900))
    async with engine.store._pool.acquire() as conn:
        assert await conn.fetch("SELECT * FROM reconcile_accounts WHERE session_id = $1", sid) == []
        assert await conn.fetch("SELECT * FROM reconcile_groups WHERE session_id = $1", sid) == []
        rows = await conn.fetch("SELECT account_id, available_balance FROM accounts WHERE session_id = $1", sid)
    assert {r["account_id"]: r["available_balance"] for r in rows} == {
        k: a.available for k, a in engine.nights[sid].state.accounts.items()
    }
