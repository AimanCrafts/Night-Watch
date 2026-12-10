"""Builders for synthetic nights. Times are minutes after 2026-12-10 22:30 Dhaka."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from app.engine.service import Engine

DHAKA = timezone(timedelta(hours=6))
BASE = datetime(2026, 12, 10, 22, 30, tzinfo=DHAKA)

ALWAYS = {"fact": "event.amount", "op": "gte", "value": 1}


def at(minute: float) -> str:
    return (BASE + timedelta(minutes=minute)).isoformat(timespec="seconds")


def customer(cid: str = "C-1", **kw) -> dict:
    c = {"id": cid, "segment": "SALARIED", "age_band": "26-35", "avg_monthly_out": 30000,
         "home_geo": "Dhaka", "account_age_days": 1000, "last_active_days": 1}
    c.update(kw)
    return c


def compiled(when: dict, decision: str, reason: str, freeze: bool = False, stop: bool = False) -> dict:
    return {"when": when, "then": {"decision": decision, "reason": reason, "freeze": freeze}, "stop": stop}


class Night:
    """Drives one session through an in-process engine."""

    def __init__(self, engine: Engine, sid: str = "S-T", accounts: dict[str, int] | None = None,
                 hold_cap: int = 5, gap_ms: int = 1500):
        self.engine = engine
        self.sid = sid
        self.accounts = accounts or {"A-1": 100000}
        self.hold_cap = hold_cap
        self.gap_ms = gap_ms
        self.seq = 0
        self.version = 0

    # -------------------------------------------------------------- rules

    def rule(self, rid: str, comp: dict, priority: int = 10, enabled: bool = True) -> dict:
        text = f"test rule {rid}: {json.dumps(comp, sort_keys=True)}"
        self.engine.compiler.register(text, comp)
        return {"id": rid, "priority": priority, "enabled": enabled, "text": text}

    def ruleset(self, rules: list[dict], default=("APPROVE", "NONE")) -> dict:
        self.version += 1
        return {"version": f"R-{self.version}", "default": {"decision": default[0], "reason": default[1]},
                "rules": rules}

    # -------------------------------------------------------------- events

    def ev(self, type_: str, minute: float, seq: int | None = None, **fields) -> dict:
        if seq is None:
            self.seq += 1
            seq = self.seq
        e = {"session_id": self.sid, "seq": seq, "received_at": at(minute), "ts": at(minute), "type": type_}
        e.update(fields)
        return e

    def start_event(self, rules: list[dict] | None = None, default=("APPROVE", "NONE")) -> dict:
        accounts = [{"account_id": a, "customer_id": "C-" + a.split("-", 1)[1], "balance": b}
                    for a, b in self.accounts.items()]
        cfg = {"night_start": at(0), "night_end": at(330), "hold_capacity_per_hour": self.hold_cap,
               "gap_timeout_ms": self.gap_ms, "accounts": accounts,
               "rules": self.ruleset(rules or [], default)}
        return self.ev("SESSION_START", 0, config=cfg)

    def transfer(self, minute: float, amount: int, account: str = "A-1", payee: str = "X-1",
                 rail: str = "NPSB", first_seen: str | None = None, seq: int | None = None, **kw) -> dict:
        cust = customer("C-" + account.split("-", 1)[1])
        fields = {"customer": cust, "account_id": account, "rail": rail, "device_id": "D-1", "geo": "Dhaka",
                  "counterparty": {"account_id": payee, "bank": "Test Bank", "name": "Payee",
                                   "first_seen": first_seen},
                  "amount": amount}
        fields.update(kw)
        return self.ev("TRANSFER", minute, seq=seq, **fields)

    def cashout(self, minute: float, amount: int, account: str = "A-1", seq: int | None = None) -> dict:
        return self.ev("MFS_CASHOUT", minute, seq=seq, customer=customer("C-" + account.split("-", 1)[1]),
                       account_id=account, amount=amount, agent_id="AG-1", geo="Dhaka")

    def salary(self, minute: float, amount: int, account: str = "A-1") -> dict:
        return self.ev("SALARY_CREDIT", minute, customer=customer("C-" + account.split("-", 1)[1]),
                       account_id=account, amount=amount, source="ACME Ltd")

    def verdict(self, minute: float, ref_seq: int, verdict: str) -> dict:
        return self.ev("ANALYST_VERDICT", minute, ref_seq=ref_seq, verdict=verdict)

    # -------------------------------------------------------------- sending

    async def send(self, event: dict) -> tuple[int, dict]:
        return await self.engine.handle(json.dumps(event).encode())

    async def start(self, rules: list[dict] | None = None, default=("APPROVE", "NONE")) -> tuple[int, dict]:
        return await self.send(self.start_event(rules, default))
