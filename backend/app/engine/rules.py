"""Live ruleset representation. Compiled conditions are filled in by the compiler service."""
from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass, field

from .evaluator import facts_read
from .features import is_reportable


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(eq=False)
class RuleSpec:
    id: str
    priority: int
    enabled: bool
    text: str
    text_hash: str
    # {"when": condition, "then": {"decision", "reason", "freeze"}, "stop": bool}
    compiled: dict | None = None
    pending: asyncio.Task | None = None


@dataclass(eq=False)
class Ruleset:
    version: str
    default_decision: str
    default_reason: str
    from_seq: int
    rules: list[RuleSpec] = field(default_factory=list)  # sorted: priority asc, then id codepoints

    def live_rules(self) -> list[RuleSpec]:
        return [r for r in self.rules if r.enabled and r.compiled is not None]

    def reportable_facts(self) -> list[str]:
        """Every built-in fact and feature an enabled rule reads, in rule order (Problem Statement §8.2)."""
        seen: dict[str, None] = {}
        for rule in self.live_rules():
            for name in facts_read(rule.compiled.get("when")):
                if is_reportable(name):
                    seen.setdefault(name, None)
        return list(seen)


def build_ruleset(spec: dict, from_seq: int) -> Ruleset:
    default = spec.get("default") or {}
    rules = [
        RuleSpec(
            id=str(r.get("id")),
            priority=r.get("priority", 0),
            enabled=r.get("enabled") is True,
            text=str(r.get("text", "")),
            text_hash=text_hash(str(r.get("text", ""))),
        )
        for r in spec.get("rules") or []
        if isinstance(r, dict)
    ]
    rules.sort(key=lambda r: (r.priority, r.id))
    return Ruleset(
        version=str(spec.get("version", "")),
        default_decision=default.get("decision", "APPROVE"),
        default_reason=default.get("reason", "NONE"),
        from_seq=from_seq,
        rules=rules,
    )
