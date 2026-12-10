"""Replay a night file (like Night_Watch_Night_0.json) and diff our answers against it.

Used by the tests (in-process engine) and scripts/replay_night.py (a deployed URL).

Delivery plan: deliveries are sent in file order. A delivery with wave "seq" is sent alone
and awaited. Consecutive deliveries that share a non-"seq" wave and block (e.g. "ooo",
block 0) form one burst: they are fired concurrently, a few ms apart, in the order given by
night["waves"][block]["order"] (a list of seqs), the way the grader scrambles them.
"""
from __future__ import annotations

import asyncio
import copy
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

Send = Callable[[dict], Awaitable[tuple[int, dict]]]

COMPARED_FIELDS = ("decision", "reason_codes", "matched_rules", "actions", "balance_after", "facts")


@dataclass
class Outcome:
    index: int
    seq: int
    type: str
    status: int
    body: dict
    ms: float
    problems: list[str] = field(default_factory=list)


def plan(night: dict) -> list[list[int]]:
    """Steps of delivery indexes; the indexes inside one step are sent concurrently, in list order."""
    deliveries = night["deliveries"]
    waves = night.get("waves") or []
    steps: list[list[int]] = []
    i = 0
    while i < len(deliveries):
        d = deliveries[i]
        wave, block = d.get("wave", "seq"), d.get("block")
        if wave == "seq" or block is None:
            steps.append([i])
            i += 1
            continue
        j = i
        while j < len(deliveries) and deliveries[j].get("wave") == wave and deliveries[j].get("block") == block:
            j += 1
        group = list(range(i, j))
        order = waves[block].get("order") if isinstance(block, int) and block < len(waves) else None
        if order:
            remaining = group[:]
            ordered: list[int] = []
            for seq in order:
                for idx in remaining:
                    if deliveries[idx]["event"].get("seq") == seq:
                        ordered.append(idx)
                        remaining.remove(idx)
                        break
            group = ordered + remaining
        steps.append(group)
        i = j
    return steps


def with_session(night: dict, session_id: str) -> dict:
    """A copy of the night with every event moved to another session id (safe to replay twice)."""
    night = copy.deepcopy(night)
    for d in night["deliveries"]:
        d["event"]["session_id"] = session_id
    return night


def compare(expected: dict, status: int, body: dict) -> list[str]:
    problems: list[str] = []
    if expected.get("status") is not None and status != expected["status"]:
        problems.append(f"status {status} != expected {expected['status']}")
    want = expected.get("body")
    if not isinstance(want, dict):
        return problems
    if "error" in want:
        if body.get("error") != want["error"]:
            problems.append(f"error {body.get('error')!r} != expected {want['error']!r}")
        return problems
    for key in COMPARED_FIELDS:
        if key not in want:
            if key in body and key == "facts":
                problems.append(f"facts present but not expected: {body['facts']}")
            continue
        got = body.get(key, "<missing>")
        if got != want[key]:
            problems.append(f"{key} {got!r} != expected {want[key]!r}")
        elif key == "facts" and list(got) != list(want[key]):
            problems.append(f"facts key order {list(got)} != expected {list(want[key])}")
    return problems


async def replay(night: dict, send: Send, stagger_s: float = 0.03) -> list[Outcome]:
    deliveries = night["deliveries"]
    results: dict[int, Outcome] = {}

    async def one(idx: int, delay: float) -> None:
        if delay:
            await asyncio.sleep(delay)
        event = deliveries[idx]["event"]
        start = time.perf_counter()
        status, body = await send(event)
        ms = (time.perf_counter() - start) * 1000
        out = Outcome(idx, event.get("seq"), event.get("type"), status, body, ms)
        out.problems = compare(deliveries[idx], status, body)
        results[idx] = out

    for step in plan(night):
        await asyncio.gather(*(one(idx, k * stagger_s) for k, idx in enumerate(step)))
    return [results[i] for i in range(len(deliveries))]


def report(outcomes: list[Outcome]) -> str:
    lines = []
    for o in outcomes:
        mark = "PASS" if not o.problems else "FAIL"
        head = f"{mark} seq={o.seq:<4} {o.type:<16} {o.status} {o.body.get('decision', o.body.get('error', '')):<10} {o.ms:7.1f} ms"
        lines.append(head)
        lines.extend(f"       - {p}" for p in o.problems)
    failed = sum(1 for o in outcomes if o.problems)
    lines.append(f"{len(outcomes) - failed}/{len(outcomes)} deliveries match")
    return "\n".join(lines)
