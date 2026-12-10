"""Request validation: the 400 error codes of Problem Statement §8.4.

An invalid event changes no state and does not take its seq's turn, so everything here
runs before the sequencer. Each invalid test event has exactly one problem, so the
first failed check decides the code.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Callable

from .model import MONEY, Event
from .timeutil import parse_date, parse_ts


class EventError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code


def _bad(code: str) -> EventError:
    return EventError(400, code)


SEGMENTS = frozenset({"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"})
AGE_BANDS = frozenset({"18-25", "26-35", "36-45", "46-59", "60+"})
RAILS = frozenset({"NPSB", "BEFTN", "RTGS", "INTERNAL"})
ENTRY_MODES = frozenset({"ONLINE", "POS"})
VERDICTS = frozenset({"FRAUD", "LEGIT"})
DECISION_VALUES = frozenset({"APPROVE", "HOLD", "DECLINE"})

ENVELOPE = ("session_id", "seq", "type", "ts", "received_at")

TYPE_FIELDS: dict[str, tuple[str, ...]] = {
    "ANALYST_VERDICT": ("ref_seq", "verdict"),
    "BENEFICIARY_ADD": ("customer", "beneficiary"),
    "BILL_PAY": ("customer", "account_id", "amount", "biller_category"),
    "CARD_TXN": ("customer", "account_id", "amount", "card_id", "merchant", "entry_mode"),
    "DEVICE_CHANGE": ("customer", "old_device_id", "new_device_id"),
    "LOGIN": ("customer", "device_id", "geo", "success"),
    "MFS_CASHOUT": ("customer", "account_id", "amount", "agent_id", "geo"),
    "PASSWORD_RESET": ("customer", "device_id", "method"),
    "REMITTANCE_IN": ("customer", "account_id", "amount", "source_country"),
    "RULES_UPDATE": ("rules",),
    "SALARY_CREDIT": ("customer", "account_id", "amount", "source"),
    "SESSION_END": (),
    "SESSION_START": ("config",),
    "SIM_SWAP": ("customer",),
    "TRANSFER": ("customer", "account_id", "amount", "rail", "device_id", "geo", "counterparty"),
}
OPTIONAL_FIELDS: dict[str, tuple[str, ...]] = {"MFS_CASHOUT": ("memo",), "TRANSFER": ("memo",)}


# --------------------------------------------------------------------------- primitives

def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _req(obj: dict, key: str) -> Any:
    if key not in obj or obj[key] is None:
        raise _bad("MISSING_FIELD")
    return obj[key]


def _str(obj: dict, key: str) -> str:
    v = _req(obj, key)
    if not isinstance(v, str):
        raise _bad("INVALID_FIELD")
    return v


def _int(obj: dict, key: str, minimum: int | None = None) -> int:
    v = _req(obj, key)
    if not _is_int(v) or (minimum is not None and v < minimum):
        raise _bad("INVALID_FIELD")
    return v


def _bool(obj: dict, key: str) -> bool:
    v = _req(obj, key)
    if not isinstance(v, bool):
        raise _bad("INVALID_FIELD")
    return v


def _enum(obj: dict, key: str, allowed: frozenset[str]) -> str:
    v = _req(obj, key)
    if not isinstance(v, str) or v not in allowed:
        raise _bad("INVALID_FIELD")
    return v


def _ts(obj: dict, key: str):
    dt = parse_ts(_req(obj, key))
    if dt is None:
        raise _bad("INVALID_FIELD")
    return dt


def _obj(obj: dict, key: str) -> dict:
    v = _req(obj, key)
    if not isinstance(v, dict):
        raise _bad("INVALID_FIELD")
    return v


def _list(obj: dict, key: str) -> list:
    v = _req(obj, key)
    if not isinstance(v, list):
        raise _bad("INVALID_FIELD")
    return v


# --------------------------------------------------------------------------- blocks

def _customer(raw: dict) -> None:
    c = _obj(raw, "customer")
    _str(c, "id")
    _enum(c, "segment", SEGMENTS)
    _enum(c, "age_band", AGE_BANDS)
    _int(c, "account_age_days", 0)
    _int(c, "last_active_days", 0)
    _int(c, "avg_monthly_out", 0)
    _str(c, "home_geo")


def _counterparty(raw: dict) -> None:
    cp = _obj(raw, "counterparty")
    _str(cp, "account_id")
    _str(cp, "bank")
    _str(cp, "name")
    if "first_seen" not in cp:  # the key is required; null means "never paid"
        raise _bad("MISSING_FIELD")
    if cp["first_seen"] is not None and parse_date(cp["first_seen"]) is None:
        raise _bad("INVALID_FIELD")


def _merchant(raw: dict) -> None:
    m = _obj(raw, "merchant")
    _str(m, "id")
    _str(m, "category")
    _str(m, "country")


def _beneficiary(raw: dict) -> None:
    b = _obj(raw, "beneficiary")
    _str(b, "account_id")
    _str(b, "bank")
    _str(b, "name")


def _ruleset_block(obj: dict, key: str) -> None:
    rs = _obj(obj, key)
    _str(rs, "version")
    default = _obj(rs, "default")
    _enum(default, "decision", DECISION_VALUES)
    _str(default, "reason")
    for rule in _list(rs, "rules"):
        if not isinstance(rule, dict):
            raise _bad("INVALID_FIELD")
        _str(rule, "id")
        _int(rule, "priority")
        _bool(rule, "enabled")
        _str(rule, "text")


def _config(raw: dict) -> None:
    cfg = _obj(raw, "config")
    _ts(cfg, "night_start")
    _ts(cfg, "night_end")
    _int(cfg, "hold_capacity_per_hour", 0)
    _int(cfg, "gap_timeout_ms", 0)
    for acct in _list(cfg, "accounts"):
        if not isinstance(acct, dict):
            raise _bad("INVALID_FIELD")
        _str(acct, "account_id")
        _str(acct, "customer_id")
        _int(acct, "balance", 0)
    _ruleset_block(cfg, "rules")


_FIELD_CHECKS: dict[str, Callable[[dict], Any]] = {
    "customer": _customer,
    "counterparty": _counterparty,
    "merchant": _merchant,
    "beneficiary": _beneficiary,
    "config": _config,
    "rules": lambda raw: _ruleset_block(raw, "rules"),
    "amount": lambda raw: _int(raw, "amount", 1),
    "success": lambda raw: _bool(raw, "success"),
    "rail": lambda raw: _enum(raw, "rail", RAILS),
    "entry_mode": lambda raw: _enum(raw, "entry_mode", ENTRY_MODES),
    "verdict": lambda raw: _enum(raw, "verdict", VERDICTS),
    "ref_seq": lambda raw: _int(raw, "ref_seq", 1),
}


# --------------------------------------------------------------------------- public API

def _reject_constant(name: str) -> Any:
    raise ValueError(f"non-standard JSON constant {name}")


def parse_body(body: bytes) -> dict:
    try:
        obj = json.loads(body, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise _bad("MALFORMED_JSON") from None
    if not isinstance(obj, dict):
        raise _bad("MALFORMED_JSON")
    return obj


def fingerprint(raw: dict) -> str:
    """Identity of a delivery for duplicate detection.

    Only the fields this contract defines count; received_at and unknown extra
    fields are ignored (Problem Statement §7.2: received_at is never used, and
    fields not listed may appear on any event).
    """
    typ = raw.get("type")
    keys = ("session_id", "seq", "type", "ts")
    if isinstance(typ, str):
        keys += TYPE_FIELDS.get(typ, ()) + OPTIONAL_FIELDS.get(typ, ())
    projected = {k: raw[k] for k in keys if k in raw}
    canonical = json.dumps(projected, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate(raw: dict) -> Event:
    """Check the envelope and the fields of the event's type. Raises EventError(400, ...)."""
    session_id = _str(raw, "session_id")
    seq = _int(raw, "seq", 1)
    typ = _req(raw, "type")
    if not isinstance(typ, str):
        raise _bad("INVALID_FIELD")
    if typ not in TYPE_FIELDS:
        raise _bad("UNKNOWN_TYPE")
    ts = _ts(raw, "ts")
    _ts(raw, "received_at")

    for name in TYPE_FIELDS[typ]:
        check = _FIELD_CHECKS.get(name)
        if check is not None:
            check(raw)
        else:
            _str(raw, name)
    if "memo" in OPTIONAL_FIELDS.get(typ, ()) and raw.get("memo") is not None:
        if not isinstance(raw["memo"], str):
            raise _bad("INVALID_FIELD")

    return Event(session_id=session_id, seq=seq, type=typ, ts=ts, raw=raw, fingerprint=fingerprint(raw))


def check_accounts(ev: Event, accounts: dict) -> None:
    """UNKNOWN_ACCOUNT: needs the night's config, so it runs after the session lookup."""
    if ev.type not in MONEY:
        return
    if ev.raw["account_id"] not in accounts:
        raise _bad("UNKNOWN_ACCOUNT")
    if ev.type == "TRANSFER" and ev.raw["rail"] == "INTERNAL":
        if ev.raw["counterparty"]["account_id"] not in accounts:
            raise _bad("UNKNOWN_ACCOUNT")


def event_from_stored(raw: dict, fp: str | None = None) -> Event:
    """Rebuild an Event from a journaled payload (recovery). The payload was valid when stored."""
    ts = parse_ts(raw.get("ts"))
    if ts is None:
        raise ValueError("stored event has no valid ts")
    return Event(
        session_id=raw["session_id"],
        seq=int(raw["seq"]),
        type=raw["type"],
        ts=ts,
        raw=raw,
        fingerprint=fp or fingerprint(raw),
    )
