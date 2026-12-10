"""Decision pipeline (Problem Statement §10.2) and money effects."""
from __future__ import annotations

from .conftest import make_engine
from .helpers import ALWAYS, Night, compiled


async def test_money_in_credits_and_approves(engine):
    n = Night(engine, accounts={"A-1": 1000})
    await n.start()
    status, body = await n.send(n.salary(5, 5000))
    assert status == 200
    assert body["decision"] == "APPROVE" and body["reason_codes"] == ["NONE"]
    assert body["balance_after"] == 6000
    assert "facts" not in body


async def test_insufficient_funds(engine):
    n = Night(engine, accounts={"A-1": 1000})
    await n.start()
    _, body = await n.send(n.transfer(5, 1001))
    assert body["decision"] == "DECLINE" and body["reason_codes"] == ["INSUFFICIENT_FUNDS"]
    assert body["balance_after"] == 1000
    _, body = await n.send(n.transfer(6, 1000))  # exactly the balance is fine
    assert body["decision"] == "APPROVE" and body["balance_after"] == 0


async def test_default_decision_and_facts(engine):
    n = Night(engine, accounts={"A-1": 50000})
    r = n.rule("R-BIG", compiled({"fact": "txn.amount_pct_of_monthly_avg", "op": "gte", "value": 500},
                                 "HOLD", "SOCIAL_ENGINEERING_SCAM"))
    await n.start([r])
    _, body = await n.send(n.transfer(5, 3000))  # 10% of 30000
    assert body["decision"] == "APPROVE" and body["matched_rules"] == []
    assert body["facts"] == {"txn.amount_pct_of_monthly_avg": 10}


async def test_freeze_then_frozen(engine):
    n = Night(engine, accounts={"A-1": 100000})
    r = n.rule("R-F", compiled({"fact": "event.amount", "op": "gte", "value": 50000},
                               "DECLINE", "ACCOUNT_TAKEOVER", freeze=True, stop=True))
    await n.start([r])
    _, body = await n.send(n.transfer(5, 60000))
    assert body["decision"] == "DECLINE"
    assert body["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
    assert body["balance_after"] == 100000
    _, body = await n.send(n.transfer(6, 10))
    assert body["decision"] == "DECLINE" and body["reason_codes"] == ["ACCOUNT_FROZEN"]
    _, body = await n.send(n.salary(7, 500))  # money in still lands on a frozen account
    assert body["decision"] == "APPROVE" and body["balance_after"] == 100500


async def test_stop_rule_ends_evaluation(engine):
    n = Night(engine)
    r1 = n.rule("R-1", compiled(ALWAYS, "HOLD", "MULE_ACTIVITY", stop=True), priority=1)
    r2 = n.rule("R-2", compiled(ALWAYS, "DECLINE", "ACCOUNT_TAKEOVER"), priority=2)
    await n.start([r1, r2])
    _, body = await n.send(n.transfer(5, 100))
    assert body["matched_rules"] == ["R-1"] and body["decision"] == "HOLD"


async def test_multi_match_most_severe_wins(engine):
    n = Night(engine)
    r1 = n.rule("R-1", compiled(ALWAYS, "HOLD", "MULE_ACTIVITY"), priority=1)
    r2 = n.rule("R-2", compiled(ALWAYS, "DECLINE", "ACCOUNT_TAKEOVER"), priority=2)
    await n.start([r1, r2])
    _, body = await n.send(n.transfer(5, 100))
    assert body["decision"] == "DECLINE"
    assert body["matched_rules"] == ["R-1", "R-2"]
    assert body["reason_codes"] == ["MULE_ACTIVITY", "ACCOUNT_TAKEOVER"]


async def test_priority_ties_by_id_and_disabled_skipped(engine):
    n = Night(engine)
    rb = n.rule("R-B", compiled({"fact": "f.out_count_10m", "op": "gte", "value": 0}, "HOLD", "MULE_ACTIVITY"), 5)
    ra = n.rule("R-A", compiled({"fact": "txn.hour", "op": "gte", "value": 0}, "HOLD", "CARD_TESTING"), 5)
    off = n.rule("R-0", compiled({"fact": "account.balance", "op": "gte", "value": 0}, "DECLINE", "MULE_ACTIVITY"),
                 1, enabled=False)
    await n.start([rb, ra, off])
    _, body = await n.send(n.transfer(5, 100))
    assert body["matched_rules"] == ["R-A", "R-B"]
    assert list(body["facts"]) == ["txn.hour", "f.out_count_10m"]  # disabled rule's fact not reported


async def test_hold_capacity_per_dhaka_hour(engine):
    n = Night(engine, accounts={"A-1": 100000}, hold_cap=1)
    r = n.rule("R-H", compiled(ALWAYS, "HOLD", "MULE_ACTIVITY"))
    await n.start([r])
    _, b1 = await n.send(n.transfer(5, 100))     # 22:35
    _, b2 = await n.send(n.transfer(20, 100))    # 22:50, same hour
    _, b3 = await n.send(n.transfer(31, 100))    # 23:01, next hour
    assert b1["decision"] == "HOLD"
    assert b2["decision"] == "APPROVE" and b2["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    assert b2["matched_rules"] == ["R-H"]
    assert b3["decision"] == "HOLD"
    assert b3["balance_after"] == 100000 - 300


async def test_verdicts_release_and_capture(engine):
    n = Night(engine, accounts={"A-1": 10000, "A-2": 0})
    r = n.rule("R-H", compiled({"fact": "event.amount", "op": "gte", "value": 1000}, "HOLD", "MULE_ACTIVITY"))
    await n.start([r])
    held_a = n.transfer(5, 2000)
    _, b = await n.send(held_a)
    assert b["decision"] == "HOLD" and b["balance_after"] == 8000
    held_b = n.transfer(6, 3000, payee="A-2", rail="INTERNAL")
    _, b = await n.send(held_b)
    assert b["balance_after"] == 5000

    status, b = await n.send(n.verdict(7, held_a["seq"], "FRAUD"))   # released back to A-1
    assert status == 200 and b["decision"] == "ACK"
    await n.send(n.verdict(8, held_b["seq"], "LEGIT"))               # captured to A-2
    _, b = await n.send(n.transfer(9, 1, account="A-1"))
    assert b["balance_after"] == 10000 - 3000 - 1
    _, b = await n.send(n.transfer(10, 1, account="A-2"))
    assert b["balance_after"] == 3000 - 1


async def test_fraud_verdict_marks_payee(engine):
    n = Night(engine, accounts={"A-1": 10000})
    r1 = n.rule("R-H", compiled({"fact": "event.amount", "op": "eq", "value": 777}, "HOLD", "MULE_ACTIVITY"), 1)
    r2 = n.rule("R-CF", compiled({"fact": "counterparty.confirmed_fraud", "op": "eq", "value": True},
                                 "DECLINE", "MULE_ACTIVITY"), 2)
    await n.start([r1, r2])
    held = n.transfer(5, 777, payee="X-BAD")
    await n.send(held)
    await n.send(n.verdict(6, held["seq"], "FRAUD"))
    _, b = await n.send(n.transfer(7, 100, payee="X-BAD"))
    assert b["decision"] == "DECLINE" and b["matched_rules"] == ["R-CF"]
    _, b = await n.send(n.transfer(8, 100, payee="X-OK"))
    assert b["decision"] == "APPROVE"
    assert b["facts"]["counterparty.confirmed_fraud"] is False


async def test_rules_update_switches_ruleset(engine):
    n = Night(engine)
    r = n.rule("R-H", compiled(ALWAYS, "HOLD", "MULE_ACTIVITY"))
    await n.start([r])
    _, b = await n.send(n.transfer(5, 100))
    assert b["decision"] == "HOLD"
    status, b = await n.send(n.ev("RULES_UPDATE", 6, rules=n.ruleset([], default=("APPROVE", "NONE"))))
    assert status == 200 and b["decision"] == "ACK"
    _, b = await n.send(n.transfer(7, 100))
    assert b["decision"] == "APPROVE" and "facts" in b and b["facts"] == {}


async def test_uncompiled_rule_cannot_match():
    engine = make_engine(compile_wait_s=0.05, rule_wait_s=0.05)
    n = Night(engine)
    await n.start([{"id": "R-X", "priority": 1, "enabled": True, "text": "never compiled: hold everything"}])
    _, b = await n.send(n.transfer(5, 100))
    assert b["decision"] == "APPROVE" and b["matched_rules"] == []
