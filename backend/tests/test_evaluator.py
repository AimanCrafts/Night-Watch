"""Rule Language semantics: strict types, missing facts, string matching."""
from __future__ import annotations

from app.engine.evaluator import eval_leaf, evaluate, facts_read
from app.engine.model import MISSING


def test_strict_types():
    assert eval_leaf(True, "eq", True)
    assert not eval_leaf(True, "eq", 1)
    assert not eval_leaf(1, "eq", True)
    assert not eval_leaf("7000", "eq", 7000)
    assert eval_leaf(7000, "gte", 7000)
    assert not eval_leaf("7000", "gte", 10)


def test_missing_is_false_except_is_missing():
    for op, value in [("eq", 1), ("neq", 1), ("gt", 1), ("lt", 1), ("in", [1]), ("not_in", [1]),
                      ("contains_any", ["x"])]:
        assert not eval_leaf(MISSING, op, value), op
    assert eval_leaf(MISSING, "is_missing", True)
    assert not eval_leaf(5, "is_missing", True)


def test_neq_and_not_in():
    assert eval_leaf("ELDERLY", "neq", "STUDENT")
    assert not eval_leaf("ELDERLY", "neq", 3)
    assert eval_leaf("POS", "not_in", ["ONLINE"])
    assert not eval_leaf("POS", "not_in", ["POS"])
    assert not eval_leaf(1, "in", [True])


def test_contains_any_folds_case_and_nfc():
    assert eval_leaf("Invest BONUS now", "contains_any", ["bonus"])
    assert eval_leaf("café payment", "contains_any", ["CAFÉ"])
    assert not eval_leaf("salary", "contains_any", ["bonus", "invest"])
    assert not eval_leaf(5, "contains_any", ["5"])


def test_groups():
    get = {"a": 1, "b": 2}.get

    def g(name):
        v = get(name)
        return MISSING if v is None else v

    assert evaluate({"all": []}, g)
    assert not evaluate({"any": []}, g)
    assert evaluate({"not": {"fact": "a", "op": "eq", "value": 2}}, g)
    assert evaluate({"any": [{"fact": "zz", "op": "eq", "value": 1}, {"fact": "b", "op": "gt", "value": 1}]}, g)
    assert not evaluate("garbage", g)


def test_facts_read_order():
    cond = {"all": [{"fact": "f.x", "op": "eq", "value": 1},
                    {"any": [{"fact": "event.amount", "op": "gte", "value": 1}, {"fact": "f.x", "op": "lt", "value": 9}]},
                    {"not": {"fact": "txn.hour", "op": "eq", "value": 3}}]}
    assert facts_read(cond) == ["f.x", "event.amount", "txn.hour"]
