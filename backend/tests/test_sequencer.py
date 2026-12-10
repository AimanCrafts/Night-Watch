"""Ordering, duplicates, gaps and validation (Problem Statement §6, §8.4)."""
from __future__ import annotations

import asyncio
import json
import random

from .helpers import Night, at


async def test_duplicate_returns_stored_response(engine):
    n = Night(engine)
    await n.start()
    t = n.transfer(5, 100)
    first = await n.send(t)
    again = dict(t, received_at=at(9))          # received_at never matters
    assert await n.send(again) == first
    assert await n.send(dict(t, extra_field="x")) == first  # unknown top-level fields ignored too


async def test_duplicate_with_other_payload_is_409(engine):
    n = Night(engine)
    await n.start()
    t = n.transfer(5, 100)
    await n.send(t)
    status, body = await n.send(dict(t, amount=101))
    assert status == 409 and body == {"error": "PAYLOAD_MISMATCH"}


async def test_out_of_order_waits_for_gap_fill(engine):
    n = Night(engine, accounts={"A-1": 1000})
    await n.start()
    a = n.transfer(5, 600)   # seq 2
    b = n.transfer(6, 600)   # seq 3
    rb, ra = await asyncio.gather(n.send(b), n.send(a))
    assert ra[1]["decision"] == "APPROVE"                                   # seq 2 decided first
    assert rb[1]["decision"] == "DECLINE" and rb[1]["reason_codes"] == ["INSUFFICIENT_FUNDS"]


async def test_gap_timeout_gives_up_then_stale(engine):
    n = Night(engine, gap_ms=150)
    await n.start()
    missing = n.transfer(5, 100)  # seq 2, never sent in time
    later = n.transfer(6, 100)    # seq 3
    status, body = await n.send(later)
    assert status == 200 and body["decision"] == "APPROVE"
    status, body = await n.send(missing)
    assert status == 409 and body == {"error": "STALE_SEQ"}


async def test_validation_errors(engine):
    n = Night(engine)
    await n.start()
    assert await engine.handle(b"{not json") == (400, {"error": "MALFORMED_JSON"})
    assert await engine.handle(b"[1,2]") == (400, {"error": "MALFORMED_JSON"})

    bad_type = n.ev("TELEPORT", 5, seq=50)
    assert await n.send(bad_type) == (400, {"error": "UNKNOWN_TYPE"})

    no_amount = n.transfer(5, 100, seq=51)
    del no_amount["amount"]
    assert await n.send(no_amount) == (400, {"error": "MISSING_FIELD"})

    float_amount = n.transfer(5, 100, seq=52)
    float_amount["amount"] = 100.5
    assert (await n.send(float_amount))[0] == 400

    other_session = dict(n.transfer(5, 100, seq=53), session_id="S-nope")
    assert await n.send(other_session) == (400, {"error": "UNKNOWN_SESSION"})

    unknown_acct = n.transfer(5, 100, account="A-404", seq=54)
    assert await n.send(unknown_acct) == (400, {"error": "UNKNOWN_ACCOUNT"})


async def test_rush_of_concurrent_cashouts(engine):
    """30 cash-outs of 1000 against 20000 fired at once in random order: exactly the first 20 seqs pass."""
    n = Night(engine, accounts={"A-1": 20000})
    await n.start()
    events = [n.cashout(5 + i * 0.01, 1000) for i in range(30)]
    shuffled = events[:]
    random.Random(7).shuffle(shuffled)
    results = await asyncio.gather(*(n.send(e) for e in shuffled))
    by_seq = {e["seq"]: r for e, r in zip(shuffled, results)}
    for e in events:
        status, body = by_seq[e["seq"]]
        assert status == 200
        if e["seq"] <= 21:
            assert body["decision"] == "APPROVE", (e["seq"], body)
        else:
            assert body["reason_codes"] == ["INSUFFICIENT_FUNDS"], (e["seq"], body)
    assert by_seq[21][1]["balance_after"] == 0


async def test_session_start_duplicate_is_idempotent(engine):
    n = Night(engine)
    start = n.start_event()
    first = await n.send(start)
    assert await n.send(json.loads(json.dumps(start))) == first
