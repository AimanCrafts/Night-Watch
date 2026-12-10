"""The decision pipeline (Problem Statement §10.2) and analyst verdicts (§10.4).

Everything here is pure: it reads NightState and returns Effects. The caller journals
the effects, then applies them (ledger.apply_effects), then answers.
"""
from __future__ import annotations

from .evaluator import evaluate
from .features import FactContext
from .ledger import Effects, Hold, Move, NightState
from .model import EXTERNAL, HOLD_SUSPENSE, MONEY_IN, Event, ack_body
from .rules import Ruleset, RuleSpec
from .timeutil import hour_bucket

SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}


def combine(matched: list[RuleSpec], ruleset: Ruleset | None) -> tuple[str, list[str]]:
    """Final decision and reason codes from the matched rules.

    The documents do not spell out what happens when several non-stop rules match.
    Team default (design doc §13): the most severe decision wins
    (DECLINE > HOLD > APPROVE), and reason_codes lists the matched rules' reasons in
    evaluation order, without duplicates, dropping NONE when a real reason is present.
    Change it here if the organizers answer differently.
    """
    if not matched:
        if ruleset is None:
            return "APPROVE", ["NONE"]
        return ruleset.default_decision, [ruleset.default_reason]
    decision = max((r.compiled["then"]["decision"] for r in matched), key=lambda d: SEVERITY.get(d, 0))
    reasons: list[str] = []
    for r in matched:
        reason = r.compiled["then"]["reason"]
        if reason not in reasons:
            reasons.append(reason)
    if len(reasons) > 1 and "NONE" in reasons:
        reasons.remove("NONE")
    return decision, reasons


def _money_body(decision: str, reasons: list[str], matched: list[str], actions: list[dict],
                balance_after: int, facts: dict | None, explanation: str) -> dict:
    body = {
        "decision": decision,
        "reason_codes": reasons,
        "matched_rules": matched,
        "actions": actions,
        "balance_after": balance_after,
    }
    if facts is not None:
        body["facts"] = facts
    body["explanation"] = explanation
    return body


def _fmt(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _out_move(ev: Event, account_id: str, amount: int) -> Move:
    if ev.type == "TRANSFER" and ev.raw.get("rail") == "INTERNAL":
        return Move(account_id, ev.raw["counterparty"]["account_id"], amount, "DEBIT")
    return Move(account_id, EXTERNAL, amount, "DEBIT")


def decide_money(state: NightState, ev: Event) -> Effects:
    account_id: str = ev.raw["account_id"]
    amount: int = ev.raw["amount"]
    acct = state.accounts[account_id]

    # 1. Money coming in: always credited, even into a frozen account. No rules.
    if ev.type in MONEY_IN:
        after = acct.available + amount
        return Effects(
            body=_money_body("APPROVE", ["NONE"], [], [], after, None,
                             f"APPROVE: {ev.type} of {amount} credited to {account_id}."),
            decision="APPROVE",
            moves=[Move(EXTERNAL, account_id, amount, "CREDIT")],
        )

    # 2. Frozen account.
    if acct.frozen:
        return Effects(
            body=_money_body("DECLINE", ["ACCOUNT_FROZEN"], [], [], acct.available, None,
                             f"DECLINE: account {account_id} is frozen (since seq {acct.frozen_at_seq})."),
            decision="DECLINE",
        )

    # 3. Funds.
    if acct.available < amount:
        return Effects(
            body=_money_body("DECLINE", ["INSUFFICIENT_FUNDS"], [], [], acct.available, None,
                             f"DECLINE: available balance {acct.available} is less than amount {amount}."),
            decision="DECLINE",
        )

    # 4. Rule engine: priority ascending, ties by id; disabled skipped; a matching stop rule ends it.
    ctx = FactContext(ev, state)
    ruleset = state.ruleset
    matched: list[RuleSpec] = []
    if ruleset is not None:
        for rule in ruleset.live_rules():
            if evaluate(rule.compiled.get("when"), ctx.get):
                matched.append(rule)
                if rule.compiled.get("stop"):
                    break
    decision, reasons = combine(matched, ruleset)
    matched_ids = [r.id for r in matched]
    facts = {name: ctx.report(name) for name in (ruleset.reportable_facts() if ruleset else [])}

    if matched:
        # Same shape as the official Night 0 reference: "HOLD by R-ATO-03 (ACCOUNT_TAKEOVER); facts: ..."
        explanation = f"{decision} by {', '.join(matched_ids)} ({', '.join(reasons)})"
    else:
        explanation = f"{decision} by default of ruleset {ruleset.version if ruleset else '-'} ({reasons[0]})"

    # 5. Hold capacity: only final HOLDs use it; capacity never comes back within the hour.
    capacity_bucket = None
    if decision == "HOLD":
        bucket = hour_bucket(ev.ts)
        if state.hold_used.get(bucket, 0) >= state.hold_cap:
            decision, reasons = "APPROVE", ["HOLD_CAPACITY_EXCEEDED"]
            explanation += f"; HOLD became APPROVE: analyst capacity for hour {bucket} is used up"
        else:
            capacity_bucket = bucket

    # 6. Freeze: final DECLINE and any matched DECLINE rule says freeze.
    actions: list[dict] = []
    freeze = None
    if decision == "DECLINE" and any(
        r.compiled["then"]["decision"] == "DECLINE" and r.compiled["then"].get("freeze") for r in matched
    ):
        actions = [{"type": "FREEZE", "account_id": account_id}]
        freeze = account_id
        explanation += f"; account {account_id} frozen"

    # 7. Apply.
    moves: list[Move] = []
    new_hold = None
    if decision == "APPROVE":
        moves.append(_out_move(ev, account_id, amount))
        after = acct.available - amount
    elif decision == "HOLD":
        moves.append(Move(account_id, HOLD_SUSPENSE, amount, "HOLD"))
        receiver = None
        if ev.type == "TRANSFER" and ev.raw.get("rail") == "INTERNAL":
            receiver = ev.raw["counterparty"]["account_id"]
        new_hold = Hold(seq=ev.seq, account_id=account_id, amount=amount, receiver=receiver, bucket=capacity_bucket)
        after = acct.available - amount
    else:
        after = acct.available

    if facts:
        explanation += "; facts: " + ", ".join(f"{k}={_fmt(v)}" for k, v in facts.items())
    return Effects(
        body=_money_body(decision, reasons, matched_ids, actions, after, facts, explanation + "."),
        decision=decision,
        moves=moves,
        new_hold=new_hold,
        capacity_bucket=capacity_bucket,
        freeze=freeze,
    )


def decide_verdict(state: NightState, ev: Event) -> Effects:
    ref = ev.raw["ref_seq"]
    verdict = ev.raw["verdict"]
    eff = Effects(body=ack_body())
    hold = state.holds.get(ref)
    if hold is not None and hold.status == "OPEN":
        if verdict == "FRAUD":  # released back to the sender
            eff.moves.append(Move(HOLD_SUSPENSE, hold.account_id, hold.amount, "RELEASE"))
            eff.resolve_hold = (ref, "RELEASED")
        else:  # LEGIT: captured as a final debit
            eff.moves.append(Move(HOLD_SUSPENSE, hold.receiver or EXTERNAL, hold.amount, "CAPTURE"))
            eff.resolve_hold = (ref, "CAPTURED")
    if verdict == "FRAUD":
        ref_ev = state.events.get(ref)
        if ref_ev is not None and ref_ev.type == "TRANSFER":
            payee = ref_ev.get("counterparty.account_id")
            if isinstance(payee, str) and payee not in state.fraud_payees:
                eff.fraud_payee = payee
    return eff


def effects_from_stored(state: NightState, ev: Event, status: int, body: dict) -> Effects:
    """Recovery: rebuild a money event's effects from the response we already gave."""
    eff = Effects(body=body, status=status)
    decision = body.get("decision") if status == 200 else None
    if decision not in ("APPROVE", "HOLD", "DECLINE"):
        return eff
    eff.decision = decision
    account_id, amount = ev.raw["account_id"], ev.raw["amount"]
    if ev.type in MONEY_IN:
        eff.moves.append(Move(EXTERNAL, account_id, amount, "CREDIT"))
    elif decision == "APPROVE":
        eff.moves.append(_out_move(ev, account_id, amount))
    elif decision == "HOLD":
        bucket = hour_bucket(ev.ts)
        receiver = None
        if ev.type == "TRANSFER" and ev.raw.get("rail") == "INTERNAL":
            receiver = ev.raw["counterparty"]["account_id"]
        eff.moves.append(Move(account_id, HOLD_SUSPENSE, amount, "HOLD"))
        eff.new_hold = Hold(seq=ev.seq, account_id=account_id, amount=amount, receiver=receiver, bucket=bucket)
        eff.capacity_bucket = bucket
    if any(a.get("type") == "FREEZE" for a in body.get("actions") or []):
        eff.freeze = account_id
    return eff
