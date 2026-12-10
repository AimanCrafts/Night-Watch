"""Golden test: the published Night 0 must replay exactly (design doc: pass this before anything else)."""
from __future__ import annotations

import json

from app.devtools.replay import plan, replay, report, with_session

from .conftest import make_engine


def _sender(engine):
    async def send(event: dict):
        return await engine.handle(json.dumps(event).encode())
    return send


def test_plan_uses_ooo_order(night0):
    steps = plan(night0)
    seqs = [[night0["deliveries"][i]["event"]["seq"] for i in step] for step in steps]
    assert seqs == [[1], [2], [4, 3], [5], [6], [7]]


async def test_night0_matches_reference(engine, night0):
    outcomes = await replay(night0, _sender(engine))
    assert all(not o.problems for o in outcomes), report(outcomes)


async def test_night0_explanation_and_body_exact(engine, night0):
    outcomes = await replay(night0, _sender(engine))
    for o, d in zip(outcomes, night0["deliveries"]):
        assert o.body == d["body"], f"seq {o.seq}: {o.body} != {d['body']}"


async def test_night0_duplicates_replay_identically(engine, night0):
    send = _sender(engine)
    first = await replay(night0, send)
    second = await replay(night0, send)  # every delivery again: stored answers, nothing re-decided
    assert [o.body for o in first] == [o.body for o in second]
    assert all(not o.problems for o in second), report(second)


async def test_night0_twice_in_parallel_sessions(night0):
    engine = make_engine()
    a, b = with_session(night0, "S-A"), with_session(night0, "S-B")
    import asyncio

    ra, rb = await asyncio.gather(replay(a, _sender(engine)), replay(b, _sender(engine)))
    assert all(not o.problems for o in ra + rb)
