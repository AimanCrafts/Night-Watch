"""Per-night ordering, duplicate handling and the gap timer.

Rules (Problem Statement §6, §8.4):
  * a seq that already has a response -> that exact response (same payload) or 409 PAYLOAD_MISMATCH
  * a seq below next_seq without a response was given up -> 409 STALE_SEQ
  * seq == next_seq is processed; anything ahead waits in a buffer
  * if the buffer waits gap_timeout_ms for a missing seq, every missing seq below the
    smallest buffered one is given up and the night moves on

Each night has at most one drain task; a buffered request only awaits a future, it never
holds a DB connection or a lock while it waits.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from .ledger import NightState
from .model import Event

log = logging.getLogger("nightwatch.sequencer")

Result = tuple[int, dict]
Processor = Callable[["Night", Event, float], Awaitable[Result]]
GiveUpHook = Callable[["Night", list[int]], None]


@dataclass
class Stored:
    status: int
    body: dict
    fingerprint: str


@dataclass(eq=False)
class Pending:
    event: Event
    future: asyncio.Future
    arrived: float  # loop.time()


@dataclass(eq=False)
class Night:
    state: NightState
    next_seq: int
    gap_s: float
    responses: dict[int, Stored] = field(default_factory=dict)
    buffer: dict[int, Pending] = field(default_factory=dict)
    draining: bool = False
    gap_handle: asyncio.TimerHandle | None = None
    last_activity: float = 0.0
    # Inspection only (Risk Desk console); never read by the decision path.
    created_at: float = field(default_factory=time.time)   # wall clock
    timings: dict[int, tuple[float, float]] = field(default_factory=dict)  # seq -> (answered at, ms since arrival)
    given_up: list[int] = field(default_factory=list)
    counters: dict[str, int] = field(default_factory=lambda: {"duplicates": 0, "mismatches": 0, "stale": 0})

    @property
    def session_id(self) -> str:
        return self.state.session_id


class Sequencer:
    def __init__(self, process: Processor, on_give_up: GiveUpHook,
                 request_timeout_s: float, max_buffer: int):
        self._process = process
        self._on_give_up = on_give_up
        self._timeout = request_timeout_s
        self._max_buffer = max_buffer

    async def submit(self, night: Night, ev: Event) -> Result:
        loop = asyncio.get_running_loop()
        night.last_activity = loop.time()
        seq = ev.seq

        stored = night.responses.get(seq)
        if stored is not None:
            if stored.fingerprint == ev.fingerprint:
                night.counters["duplicates"] += 1
                return stored.status, stored.body
            night.counters["mismatches"] += 1
            return 409, {"error": "PAYLOAD_MISMATCH"}
        if seq < night.next_seq:
            night.counters["stale"] += 1
            return 409, {"error": "STALE_SEQ"}

        pending = night.buffer.get(seq)
        if pending is not None:  # same seq already waiting: share its answer
            if pending.event.fingerprint != ev.fingerprint:
                night.counters["mismatches"] += 1
                return 409, {"error": "PAYLOAD_MISMATCH"}
            night.counters["duplicates"] += 1
            future = pending.future
        else:
            if len(night.buffer) >= self._max_buffer:
                return 503, {"error": "BUSY"}
            future = loop.create_future()
            night.buffer[seq] = Pending(ev, future, loop.time())
            self._kick(night)

        try:
            return await asyncio.wait_for(asyncio.shield(future), timeout=self._timeout)
        except TimeoutError:
            log.error("request timed out waiting session=%s seq=%s next_seq=%s",
                      night.session_id, seq, night.next_seq)
            return 503, {"error": "TIMEOUT"}

    # ------------------------------------------------------------------ draining

    def _kick(self, night: Night) -> None:
        if night.draining:
            return  # the running drain loop picks new arrivals up
        night.draining = True
        asyncio.get_running_loop().create_task(self._drain(night))

    async def _drain(self, night: Night) -> None:
        try:
            while (pending := night.buffer.get(night.next_seq)) is not None:
                del night.buffer[night.next_seq]
                ev = pending.event
                try:
                    result = await self._process(night, ev, pending.arrived)
                except Exception:  # never stall a night on a bug
                    log.exception("processing failed session=%s seq=%s", night.session_id, ev.seq)
                    result = (500, {"error": "INTERNAL"})
                night.responses[ev.seq] = Stored(result[0], result[1], ev.fingerprint)
                night.timings[ev.seq] = (time.time(), (asyncio.get_running_loop().time() - pending.arrived) * 1000)
                night.next_seq = ev.seq + 1
                if not pending.future.done():
                    pending.future.set_result(result)
        finally:
            night.draining = False
            self._arm_gap(night)

    # ------------------------------------------------------------------ gap timer

    def _deadline(self, night: Night) -> float:
        return min(p.arrived for p in night.buffer.values()) + night.gap_s

    def _arm_gap(self, night: Night) -> None:
        if not night.buffer or night.gap_handle is not None:
            return
        loop = asyncio.get_running_loop()
        delay = max(0.0, self._deadline(night) - loop.time())
        night.gap_handle = loop.call_later(delay, self._gap_fire, night)

    def _gap_fire(self, night: Night) -> None:
        night.gap_handle = None
        if night.draining or not night.buffer:
            return  # the drain loop re-arms when it finishes
        if night.next_seq in night.buffer:
            self._kick(night)
            return
        loop = asyncio.get_running_loop()
        if loop.time() + 0.001 < self._deadline(night):
            self._arm_gap(night)
            return
        smallest = min(night.buffer)
        lost = list(range(night.next_seq, smallest))
        log.info("gap timeout session=%s giving up seqs %s..%s", night.session_id, lost[0], lost[-1])
        night.next_seq = smallest
        night.given_up.extend(lost[-1000:])
        self._on_give_up(night, lost)
        self._kick(night)
