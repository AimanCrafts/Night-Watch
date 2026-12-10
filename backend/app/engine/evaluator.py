"""Condition-tree evaluation (Rule Language §1.3-1.4).

Every condition is exactly true or false; nothing raises. For every operator except
is_missing, a leaf is false when the fact is missing/null or of a type the operator
does not accept -- including neq and not_in. A surrounding `not` flips that false.
"""
from __future__ import annotations

import unicodedata
from typing import Any, Callable, Iterator

from .model import MISSING, json_kind, same_value

OPERATORS = frozenset({"eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "contains_any", "is_missing"})

FactGetter = Callable[[str], Any]


def _fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).lower()


def eval_leaf(fact: Any, op: Any, value: Any) -> bool:
    if op == "is_missing":
        return fact is MISSING
    if fact is MISSING:
        return False
    kind = json_kind(fact)
    if kind is None:  # arrays / objects: no operator accepts them
        return False

    if op == "eq" or op == "neq":
        if json_kind(value) != kind:
            return False
        return fact == value if op == "eq" else fact != value

    if op in ("gt", "gte", "lt", "lte"):
        if kind != "num" or json_kind(value) != "num":
            return False
        if op == "gt":
            return fact > value
        if op == "gte":
            return fact >= value
        if op == "lt":
            return fact < value
        return fact <= value

    if op == "in" or op == "not_in":
        if not isinstance(value, list):
            return False
        hit = any(same_value(fact, element) for element in value)
        return hit if op == "in" else not hit

    if op == "contains_any":
        if kind != "str" or not isinstance(value, list):
            return False
        haystack = _fold(fact)
        return any(isinstance(el, str) and _fold(el) in haystack for el in value)

    return False  # unknown operator


def evaluate(cond: Any, get: FactGetter, _depth: int = 0) -> bool:
    if not isinstance(cond, dict) or _depth > 64:
        return False
    if "all" in cond:
        children = cond["all"]
        return isinstance(children, list) and all(evaluate(c, get, _depth + 1) for c in children)
    if "any" in cond:
        children = cond["any"]
        return isinstance(children, list) and any(evaluate(c, get, _depth + 1) for c in children)
    if "not" in cond:
        return not evaluate(cond["not"], get, _depth + 1)
    fact = cond.get("fact")
    if not isinstance(fact, str):
        return False
    return eval_leaf(get(fact), cond.get("op"), cond.get("value"))


def iter_leaves(cond: Any, _depth: int = 0) -> Iterator[dict]:
    if not isinstance(cond, dict) or _depth > 64:
        return
    for key in ("all", "any"):
        if key in cond and isinstance(cond[key], list):
            for child in cond[key]:
                yield from iter_leaves(child, _depth + 1)
            return
    if "not" in cond:
        yield from iter_leaves(cond["not"], _depth + 1)
        return
    if isinstance(cond.get("fact"), str):
        yield cond


def facts_read(cond: Any) -> list[str]:
    """Fact names a condition reads, in order of first appearance."""
    seen: dict[str, None] = {}
    for leaf in iter_leaves(cond):
        seen.setdefault(leaf["fact"], None)
    return list(seen)
