"""The Night Watch engine: one /decide request in, one response out.

    parse -> validate (400) -> session lookup -> sequencer (409 / wait / dedup)
          -> process: compile wait | pipeline -> journal (Postgres) -> apply to memory -> answer

Memory holds the live state of every night (fast path, features computed in memory).
Postgres is the journal: one round trip per event, and recovery replays it on restart.
"""
from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from ..core.config import Settings
from .ledger import Account, Effects, NightState, apply_effects
from .model import MONEY_IN, MONEY_OUT, Event, ack_body
from .pipeline import decide_money, decide_verdict, effects_from_stored
from .rules import build_ruleset
from .sequencer import Night, Result, Sequencer, Stored
from .timeutil import parse_ts
from .validate import EventError, check_accounts, event_from_stored, parse_body, validate

if TYPE_CHECKING:
    from ..compiler.service import CompilerService
    from ..db.repo import Store

log = logging.getLogger("nightwatch.engine")


class Engine:
    def __init__(self, settings: Settings, compiler: "CompilerService", store: "Store"):
        self.settings = settings
        self.compiler = compiler
        self.store = store
        self.nights: dict[str, Night] = {}
        self.sequencer = Sequencer(self._process, self._give_up,
                                   settings.request_timeout_s, settings.max_buffer_per_night)

    # ------------------------------------------------------------------ request entry

    async def handle(self, body: bytes) -> Result:
        try:
            raw = parse_body(body)
            ev = validate(raw)
            night = self.nights.get(ev.session_id)
            if night is None:
                if ev.type != "SESSION_START":
                    raise EventError(400, "UNKNOWN_SESSION")
                night = self._create_night(ev)
            check_accounts(ev, night.state.accounts)
        except EventError as err:
            return err.status, {"error": err.code}
        return await self.sequencer.submit(night, ev)

    def _new_state(self, ev: Event) -> NightState:
        cfg = ev.raw["config"]
        accounts = {
            a["account_id"]: Account(a["account_id"], a["customer_id"], a["balance"], a["balance"])
            for a in cfg["accounts"]
        }
        return NightState(
            session_id=ev.session_id,
            night_start=parse_ts(cfg["night_start"]),
            night_end=parse_ts(cfg["night_end"]),
            hold_cap=cfg["hold_capacity_per_hour"],
            gap_timeout_ms=cfg["gap_timeout_ms"],
            accounts=accounts,
        )

    def _create_night(self, ev: Event) -> Night:
        self._evict_if_needed()
        state = self._new_state(ev)
        night = Night(state=state, next_seq=ev.seq, gap_s=state.gap_timeout_ms / 1000.0)
        self.nights[ev.session_id] = night
        return night

    def _evict_if_needed(self) -> None:
        if len(self.nights) < self.settings.max_nights:
            return
        ended = sorted((n for n in self.nights.values() if n.state.ended and not n.buffer),
                       key=lambda n: n.last_activity)
        for night in ended[: max(1, len(ended) // 4)]:
            del self.nights[night.session_id]

    # ------------------------------------------------------------------ processing

    async def _process(self, night: Night, ev: Event, arrived: float) -> Result:
        state = night.state
        loop = asyncio.get_running_loop()

        if ev.type in ("SESSION_START", "RULES_UPDATE"):
            spec = ev.raw["config"]["rules"] if ev.type == "SESSION_START" else ev.raw["rules"]
            ruleset = build_ruleset(spec, from_seq=ev.seq)
            self.compiler.prepare(ruleset)
            await self.compiler.wait(ruleset, deadline=arrived + self.settings.compile_wait_s)
            eff = Effects(body=ack_body(), ruleset=ruleset)
        elif ev.type in MONEY_OUT:
            acct = state.accounts[ev.raw["account_id"]]
            if not acct.frozen and acct.available >= ev.raw["amount"]:  # it will reach the rule engine
                await self.compiler.wait(state.ruleset, deadline=arrived + self.settings.rule_wait_s)
            eff = decide_money(state, ev)
        elif ev.type in MONEY_IN:
            eff = decide_money(state, ev)
        elif ev.type == "ANALYST_VERDICT":
            eff = decide_verdict(state, ev)
        elif ev.type == "SESSION_END":
            eff = Effects(body=ack_body(), ended=True)
        else:
            eff = Effects(body=ack_body())

        await self.store.record(state, ev, eff)  # journal first (best effort), then memory
        apply_effects(state, ev, eff)
        if ev.type in MONEY_OUT or ev.type in MONEY_IN:
            log.info("decided session=%s seq=%s type=%s decision=%s ms=%.1f", ev.session_id, ev.seq, ev.type,
                     eff.body.get("decision"), (loop.time() - arrived) * 1000)
        return eff.status, eff.body

    def _give_up(self, night: Night, seqs: list[int]) -> None:
        self.store.record_given_up(night.session_id, seqs)

    # ------------------------------------------------------------------ recovery

    def restore_night(self, rows: list[dict]) -> Night | None:
        """Rebuild one night from its journal rows (seq order): state, responses, next_seq.

        Money events re-apply the decision we already answered; they are not re-decided.
        """
        if not rows or rows[0]["status"] != "PROCESSED" or (rows[0]["payload"] or {}).get("type") != "SESSION_START":
            return None
        first = event_from_stored(rows[0]["payload"], rows[0]["payload_hash"])
        state = self._new_state(first)
        night = Night(state=state, next_seq=first.seq, gap_s=state.gap_timeout_ms / 1000.0)
        night.created_at = rows[0].get("created_at") or night.created_at  # the console sorts nights by it
        for row in rows:
            seq = row["seq"]
            if row["status"] == "PROCESSED" and row["payload"] is not None:
                ev = event_from_stored(row["payload"], row["payload_hash"])
                status, body = row["http_status"] or 200, row["body"] or ack_body()
                if ev.type in ("SESSION_START", "RULES_UPDATE"):
                    spec = ev.raw["config"]["rules"] if ev.type == "SESSION_START" else ev.raw["rules"]
                    ruleset = build_ruleset(spec, from_seq=ev.seq)
                    self.compiler.prepare(ruleset)
                    eff = Effects(body=body, status=status, ruleset=ruleset)
                elif ev.type in MONEY_IN or ev.type in MONEY_OUT:
                    eff = effects_from_stored(state, ev, status, body)
                elif ev.type == "ANALYST_VERDICT":
                    eff = decide_verdict(state, ev)
                    eff.body, eff.status = body, status
                else:
                    eff = Effects(body=body, status=status, ended=ev.type == "SESSION_END")
                apply_effects(state, ev, eff)
                night.responses[seq] = Stored(status, body, ev.fingerprint)
            else:
                night.given_up.append(seq)
            night.next_seq = max(night.next_seq, seq + 1)
        self.nights[state.session_id] = night
        return night
