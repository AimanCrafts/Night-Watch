"""Per-night bank state and the double-entry money model.

Every money movement is a `Move` (src -> dst, amount). Applied to memory it changes
available balances; written to Postgres it becomes two ledger legs that sum to zero.
`EXTERNAL` and `HOLD_SUSPENSE` are system accounts:

    money in            EXTERNAL      -> A-x
    APPROVE out         A-x           -> EXTERNAL (or A-y on INTERNAL)
    HOLD                A-x           -> HOLD_SUSPENSE
    LEGIT on open hold  HOLD_SUSPENSE -> EXTERNAL (or A-y on INTERNAL)
    FRAUD on open hold  HOLD_SUSPENSE -> A-x
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from .model import Event
from .rules import Ruleset

_LEDGER_NS = uuid.UUID("6f1c2a4e-8b7d-4c3e-9a51-2d0e7f3b9c11")


@dataclass
class Account:
    account_id: str
    customer_id: str
    opening: int
    available: int
    frozen_at_seq: int | None = None

    @property
    def frozen(self) -> bool:
        return self.frozen_at_seq is not None


@dataclass
class Hold:
    seq: int
    account_id: str
    amount: int
    receiver: str | None  # A- account credited on LEGIT (INTERNAL transfers only)
    bucket: str           # Dhaka hour the held event happened in
    status: str = "OPEN"  # OPEN | RELEASED | CAPTURED
    resolved_by: int | None = None


@dataclass(eq=False)
class NightState:
    session_id: str
    night_start: datetime
    night_end: datetime
    hold_cap: int
    gap_timeout_ms: int
    accounts: dict[str, Account]
    ruleset: Ruleset | None = None
    holds: dict[int, Hold] = field(default_factory=dict)
    hold_used: dict[str, int] = field(default_factory=dict)
    fraud_payees: set[str] = field(default_factory=set)
    history: list[Event] = field(default_factory=list)   # processed events, seq order
    events: dict[int, Event] = field(default_factory=dict)
    decisions: dict[int, str] = field(default_factory=dict)  # stored decision per seq
    ended: bool = False


@dataclass
class Move:
    src: str
    dst: str
    amount: int
    kind: str  # CREDIT | DEBIT | HOLD | RELEASE | CAPTURE


@dataclass
class Effects:
    """Everything one processed event changes. Computed without mutating state."""

    body: dict
    status: int = 200
    decision: str | None = None
    moves: list[Move] = field(default_factory=list)
    new_hold: Hold | None = None
    resolve_hold: tuple[int, str] | None = None  # (held seq, RELEASED | CAPTURED)
    capacity_bucket: str | None = None
    freeze: str | None = None
    fraud_payee: str | None = None
    ruleset: Ruleset | None = None
    ended: bool = False


def post_balances(state: NightState, eff: Effects) -> dict[str, int]:
    """Available balances of the accounts this event touches, after its effects."""
    out: dict[str, int] = {}
    for m in eff.moves:
        for acct_id in (m.src, m.dst):
            if acct_id in state.accounts and acct_id not in out:
                out[acct_id] = state.accounts[acct_id].available
    for m in eff.moves:
        if m.src in out:
            out[m.src] -= m.amount
        if m.dst in out:
            out[m.dst] += m.amount
    return out


def ledger_legs(session_id: str, seq: int, eff: Effects) -> list[dict]:
    """Two legs per move, deterministic txn_group so a replayed night writes identical rows."""
    legs: list[dict] = []
    for i, m in enumerate(eff.moves):
        group = str(uuid.uuid5(_LEDGER_NS, f"{session_id}:{seq}:{i}"))
        legs.append({"txn_group": group, "account_id": m.src, "amount": -m.amount, "kind": m.kind})
        legs.append({"txn_group": group, "account_id": m.dst, "amount": m.amount, "kind": m.kind})
    return legs


def apply_effects(state: NightState, ev: Event, eff: Effects) -> None:
    for m in eff.moves:
        if m.src in state.accounts:
            state.accounts[m.src].available -= m.amount
        if m.dst in state.accounts:
            state.accounts[m.dst].available += m.amount
    if eff.new_hold is not None:
        state.holds[eff.new_hold.seq] = eff.new_hold
    if eff.resolve_hold is not None:
        hold = state.holds[eff.resolve_hold[0]]
        hold.status = eff.resolve_hold[1]
        hold.resolved_by = ev.seq
    if eff.capacity_bucket is not None:
        state.hold_used[eff.capacity_bucket] = state.hold_used.get(eff.capacity_bucket, 0) + 1
    if eff.freeze is not None:
        acct = state.accounts[eff.freeze]
        if acct.frozen_at_seq is None:
            acct.frozen_at_seq = ev.seq
    if eff.fraud_payee is not None:
        state.fraud_payees.add(eff.fraud_payee)
    if eff.ruleset is not None:
        state.ruleset = eff.ruleset
    if eff.ended:
        state.ended = True
    if eff.decision is not None:
        state.decisions[ev.seq] = eff.decision
    state.history.append(ev)
    state.events[ev.seq] = ev
