"""Deterministic outcome extraction (decision, reason, freeze, stop).

The desk always says the outcome with fixed words (Rule Language §1.7), so regexes are
more reliable than the LLM here. A part is only returned when exactly one reading fits;
otherwise it is None and the LLM's value is used.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_DECISION = {
    "APPROVE": re.compile(r"\bapprov(?:e|es|ed|ing)\b", re.I),
    "HOLD": re.compile(r"\b(?:hold|holds|held|holding)\b", re.I),
    "DECLINE": re.compile(r"\bdeclin(?:e|es|ed|ing)\b", re.I),
}
_REASON = {
    "ACCOUNT_TAKEOVER": re.compile(r"\baccount[\s-]+takeovers?\b", re.I),
    "MULE_ACTIVITY": re.compile(r"\bmule[\s-]+activit(?:y|ies)\b", re.I),
    "SOCIAL_ENGINEERING_SCAM": re.compile(r"\bsocial[\s-]+engineering[\s-]+scams?\b", re.I),
    "CARD_TESTING": re.compile(r"\bcard[\s-]+testing\b", re.I),
    "DORMANT_REACTIVATION": re.compile(r"\bdormant[\s-]+reactivations?\b", re.I),
    "NONE": re.compile(r"\bno[\s-]+fraud[\s-]+reason\b", re.I),
}
_FREEZE = re.compile(r"\b(?:freeze|freezes|freezing|froze|frozen)\b", re.I)
_STOP_TRUE = re.compile(
    r"\b(?:don't|dont|do\s+not|never|not)\s+(?:check|checking|evaluate|look\s+at)\s+any\s+(?:further|more|other)\s+rules?\b"
    r"|\bno\s+further\s+rules?\b",
    re.I,
)
_STOP_FALSE = re.compile(r"\bkeep\s+(?:on\s+)?checking\b|\bcontinue\s+(?:checking|with)\s+the\s+rest\b", re.I)


@dataclass(frozen=True)
class Outcome:
    decision: str | None
    reason: str | None
    freeze: bool
    stop: bool | None


def _strip_quotes(text: str) -> str:
    """Quoted values (memo words, names) must never be read as outcome words."""
    return re.sub(r'"[^"]*"|“[^”]*”', " ", text)


def parse_outcome(text: str) -> Outcome:
    plain = _strip_quotes(text.replace("’", "'"))
    decisions = [d for d, rx in _DECISION.items() if rx.search(plain)]
    reasons = [r for r, rx in _REASON.items() if rx.search(plain)]
    stop_true = bool(_STOP_TRUE.search(plain))
    stop_false = bool(_STOP_FALSE.search(plain))
    decision = decisions[0] if len(decisions) == 1 else None
    return Outcome(
        decision=decision,
        reason=reasons[0] if len(reasons) == 1 else None,
        freeze=bool(_FREEZE.search(plain)) and decision in (None, "DECLINE"),
        stop=stop_true if stop_true != stop_false else None,
    )
