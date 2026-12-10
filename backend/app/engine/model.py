"""Shared constants, the MISSING sentinel and the validated Event value object."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any


class _Missing:
    """A fact that is absent or null. Distinct from every JSON value, including null."""

    __slots__ = ()

    def __repr__(self) -> str:
        return "MISSING"

    def __bool__(self) -> bool:
        return False


MISSING: Any = _Missing()

MONEY_IN = frozenset({"SALARY_CREDIT", "REMITTANCE_IN"})
MONEY_OUT = frozenset({"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"})
MONEY = MONEY_IN | MONEY_OUT

# System accounts used only by the double-entry ledger.
EXTERNAL = "EXTERNAL"
HOLD_SUSPENSE = "HOLD_SUSPENSE"

DECISIONS = ("APPROVE", "HOLD", "DECLINE")
REASONS = (
    "ACCOUNT_TAKEOVER",
    "MULE_ACTIVITY",
    "SOCIAL_ENGINEERING_SCAM",
    "CARD_TESTING",
    "DORMANT_REACTIVATION",
    "NONE",
)


def ack_body() -> dict:
    return {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}


def dig(obj: Any, path: str) -> Any:
    """Dotted-path lookup. Absent keys and null values are MISSING."""
    cur = obj
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return MISSING
        cur = cur[part]
    return MISSING if cur is None else cur


def json_kind(value: Any) -> str | None:
    """JSON scalar type. Booleans are not numbers. Null, arrays and objects compare with nothing."""
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "num"
    if isinstance(value, str):
        return "str"
    return None


def same_value(a: Any, b: Any) -> bool:
    """Strict equality: same JSON scalar type and equal value."""
    kind = json_kind(a)
    return kind is not None and kind == json_kind(b) and a == b


@dataclass(slots=True, eq=False)
class Event:
    session_id: str
    seq: int
    type: str
    ts: datetime  # when it happened, in Dhaka time
    raw: dict     # the payload exactly as received
    fingerprint: str  # identity for duplicate detection (received_at excluded)

    def get(self, path: str) -> Any:
        return dig(self.raw, path)
