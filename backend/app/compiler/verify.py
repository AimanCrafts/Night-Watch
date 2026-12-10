"""Deterministic checks on an LLM-compiled rule. Errors are fed back to the LLM for one retry.

The desk's conventions make these checks sound: numbers are always said in digits
exactly as in the rule, quoted text is always an exact value, and every fact is named
so that exactly one keyword fits.
"""
from __future__ import annotations

import re
from typing import Any

from ..engine.evaluator import OPERATORS, iter_leaves
from .keywords import ALL_FACTS
from .outcome import Outcome

UNDEFINED_PREFIX = "UNDEFINED:"
_QUOTED = re.compile(r'"([^"]*)"|“([^”]*)”')
_DIGITS = re.compile(r"\d+")
_VALID_DECISIONS = {"APPROVE", "HOLD", "DECLINE"}
_VALID_REASONS = {"ACCOUNT_TAKEOVER", "MULE_ACTIVITY", "SOCIAL_ENGINEERING_SCAM", "CARD_TESTING",
                  "DORMANT_REACTIVATION", "NONE"}


def quoted_strings(text: str) -> list[str]:
    return [m.group(1) if m.group(1) is not None else m.group(2) for m in _QUOTED.finditer(text)]


def _text_numbers(text: str) -> set[int]:
    unquoted = _QUOTED.sub(" ", text)
    return {int(d) for d in _DIGITS.findall(unquoted)}


def _structure_errors(node: Any, depth: int, errors: list[str]) -> None:
    if depth > 6:
        errors.append("nesting is deeper than the language allows (max 5 levels)")
        return
    if not isinstance(node, dict):
        errors.append(f"condition must be an object, got {node!r}")
        return
    groups = [k for k in ("all", "any", "not") if k in node]
    if groups:
        if len(node) != 1:
            errors.append(f"a group node must have exactly one key, got {sorted(node)}")
        key = groups[0]
        if key == "not":
            _structure_errors(node["not"], depth + 1, errors)
        elif not isinstance(node[key], list):
            errors.append(f"'{key}' must be a list")
        else:
            for child in node[key]:
                _structure_errors(child, depth + 1, errors)
        return
    fact, op = node.get("fact"), node.get("op")
    if not isinstance(fact, str):
        errors.append(f"leaf has no fact name: {node!r}")
        return
    if op not in OPERATORS:
        errors.append(f"unknown operator {op!r} on {fact}")
        return
    value = node.get("value")
    if op in ("in", "not_in", "contains_any") and not isinstance(value, list):
        errors.append(f"{op} on {fact} needs a list value")
    if op in ("gt", "gte", "lt", "lte") and (isinstance(value, bool) or not isinstance(value, (int, float))):
        errors.append(f"{op} on {fact} needs a number value")


def _values(cond: Any) -> tuple[list[Any], list[str]]:
    """All scalar values used in leaves (numbers and strings), flattening lists."""
    nums: list[Any] = []
    strs: list[str] = []
    for leaf in iter_leaves(cond):
        value = leaf.get("value")
        items = value if isinstance(value, list) else [value]
        for item in items:
            if isinstance(item, bool):
                continue
            if isinstance(item, (int, float)):
                nums.append(item)
            elif isinstance(item, str):
                strs.append(item)
    return nums, strs


def verify(text: str, compiled: dict, outcome: Outcome) -> list[str]:
    errors: list[str] = []
    when = compiled.get("when")
    _structure_errors(when, 1, errors)

    then = compiled.get("then") or {}
    if then.get("decision") not in _VALID_DECISIONS:
        errors.append(f"then.decision must be one of {sorted(_VALID_DECISIONS)}")
    if then.get("reason") not in _VALID_REASONS:
        errors.append(f"then.reason must be one of {sorted(_VALID_REASONS)}")
    if not isinstance(compiled.get("stop"), bool):
        errors.append("stop must be true or false")

    facts = [leaf["fact"] for leaf in iter_leaves(when)]
    for fact in facts:
        if fact not in ALL_FACTS and not fact.startswith(UNDEFINED_PREFIX):
            errors.append(
                f"'{fact}' is not a keyword of the table. Use an exact keyword, or "
                f"'{UNDEFINED_PREFIX}<words>' if the table defines nothing that fits exactly."
            )

    nums, strs = _values(when)
    text_nums = _text_numbers(text)
    used = {abs(int(n)) for n in nums if float(n).is_integer()}
    covered = set(used)
    for s in strs:
        covered |= {int(d) for d in _DIGITS.findall(s)}
    for fact in facts:  # windows live in fact names: f.out_count_10m, UNDEFINED:... 50 minutes
        covered |= {int(d) for d in _DIGITS.findall(fact)}
    for n in sorted(text_nums - covered):
        errors.append(f"the number {n} in the text is not used anywhere in the rule")
    for n in sorted(used - text_nums):
        errors.append(f"the number {n} does not appear in the text")

    for q in quoted_strings(text):
        if q not in strs:
            errors.append(f'the quoted text "{q}" must appear exactly (same case, spaces, characters) as a value')

    llm_then = compiled.get("then") or {}
    if outcome.decision and llm_then.get("decision") != outcome.decision:
        errors.append(f"the outcome says {outcome.decision}, not {llm_then.get('decision')}")
    if outcome.reason and llm_then.get("reason") != outcome.reason:
        errors.append(f"the reason said is {outcome.reason}, not {llm_then.get('reason')}")
    if outcome.stop is not None and compiled.get("stop") != outcome.stop:
        errors.append(f"stop should be {str(outcome.stop).lower()}")
    return errors
