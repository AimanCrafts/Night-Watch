"""Features (f.*) and built-in facts (Rule Language §1.5-1.6 and the keyword table).

Every feature is declared once as a `Feature` spec. The same specs drive both the
computation here and the keyword-table text the rule compiler shows the LLM
(compiler/keywords.py), so the two can never disagree.

History = every valid, non-duplicate event already processed in this night, in seq
order, whatever decision it got. Windows are [t - W, t], both ends included.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Callable

from .model import MISSING, MONEY_OUT, Event, json_kind, same_value
from .timeutil import parse_date, whole_minutes

if TYPE_CHECKING:
    from .ledger import NightState

OUT_TYPES = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")


@dataclass(frozen=True)
class Feature:
    kind: str                  # count | distinct | sum | max | latest | since
    types: tuple[str, ...]     # event types that count
    key: str                   # path shared with the current event
    minutes: int | None = None  # window (None for latest / since)
    current: bool = False      # the current event also counts if it qualifies
    field: str | None = None   # distinct: values of; latest: value of
    filt: Callable[[Event], bool] | None = None
    filt_text: str = ""        # filter in words, for the keyword table


def _failed(e: Event) -> bool:
    return e.get("success") is False


def _succeeded(e: Event) -> bool:
    return e.get("success") is True


def _amount_at_least(n: int) -> Callable[[Event], bool]:
    def check(e: Event) -> bool:
        a = e.get("amount")
        return json_kind(a) == "num" and a >= n
    return check


def _amount_at_most(n: int) -> Callable[[Event], bool]:
    def check(e: Event) -> bool:
        a = e.get("amount")
        return json_kind(a) == "num" and a <= n
    return check


def _first_seen_missing(e: Event) -> bool:
    return e.get("counterparty.first_seen") is MISSING


FEATURES: dict[str, Feature] = {}


def _f(name: str, **spec: Any) -> None:
    FEATURES[name] = Feature(**spec)


ACCOUNT, CUSTOMER, CARD, DEVICE, PAYEE = "account_id", "customer.id", "card_id", "device_id", "counterparty.account_id"
FAILED_TEXT = "whose event.success equals false"

_f("f.agents_90m", kind="distinct", types=("MFS_CASHOUT",), key=ACCOUNT, minutes=90, current=True, field="agent_id")
_f("f.bills_20m", kind="count", types=("BILL_PAY",), key=ACCOUNT, minutes=20)
_f("f.card_30m", kind="count", types=("CARD_TXN",), key=CARD, minutes=30)
_f("f.card_cnt_5m", kind="count", types=("CARD_TXN",), key=CARD, minutes=5)
_f("f.card_count_10m", kind="count", types=("CARD_TXN",), key=CARD, minutes=10)
_f("f.card_max_120m", kind="max", types=("CARD_TXN",), key=CARD, minutes=120, current=True)
_f("f.card_max_30m", kind="max", types=("CARD_TXN",), key=CARD, minutes=30)
_f("f.card_txn_15m", kind="count", types=("CARD_TXN",), key=CARD, minutes=15)
_f("f.cash_count_60m", kind="count", types=("MFS_CASHOUT",), key=CUSTOMER, minutes=60)
_f("f.cash_max_45m", kind="max", types=("MFS_CASHOUT",), key=ACCOUNT, minutes=45)
_f("f.cashouts_10m", kind="count", types=("MFS_CASHOUT",), key=ACCOUNT, minutes=10)
_f("f.cp_senders_30m", kind="distinct", types=("TRANSFER",), key=PAYEE, minutes=30, current=True, field="account_id")
_f("f.cust_amt_60m", kind="sum", types=("TRANSFER", "LOGIN"), key=CUSTOMER, minutes=60)
_f("f.dev_big_60m", kind="count", types=("TRANSFER", "MFS_CASHOUT"), key=DEVICE, minutes=60,
   filt=_amount_at_least(10000), filt_text="whose event.amount is at least 10000")
_f("f.dev_fail_30m", kind="count", types=("LOGIN",), key=DEVICE, minutes=30, filt=_failed, filt_text=FAILED_TEXT)
_f("f.dev_people_60m", kind="distinct", types=("LOGIN", "TRANSFER"), key=DEVICE, minutes=60, field="customer.id")
_f("f.devices_60m", kind="distinct", types=("LOGIN",), key=CUSTOMER, minutes=60, field="device_id")
_f("f.failed_25m", kind="count", types=("LOGIN",), key=CUSTOMER, minutes=25, filt=_failed, filt_text=FAILED_TEXT)
for _n in (20, 30, 45, 60):
    _f(f"f.failed_logins_{_n}m", kind="count", types=("LOGIN",), key=CUSTOMER, minutes=_n,
       filt=_failed, filt_text=FAILED_TEXT)
_f("f.last_memo", kind="latest", types=("TRANSFER",), key=ACCOUNT, field="memo")
_f("f.last_out_memo", kind="latest", types=("TRANSFER", "MFS_CASHOUT"), key=ACCOUNT, field="memo")
_f("f.last_reset_method", kind="latest", types=("PASSWORD_RESET",), key=CUSTOMER, field="method")
_f("f.mins_since_device_change", kind="since", types=("DEVICE_CHANGE",), key=CUSTOMER)
_f("f.mins_since_fail", kind="since", types=("LOGIN",), key=CUSTOMER, filt=_failed, filt_text=FAILED_TEXT)
_f("f.mins_since_login", kind="since", types=("LOGIN",), key=CUSTOMER, filt=_succeeded,
   filt_text="whose event.success equals true")
_f("f.mins_since_out", kind="since", types=OUT_TYPES, key=ACCOUNT)
_f("f.mins_since_reset", kind="since", types=("PASSWORD_RESET",), key=CUSTOMER)
_f("f.mins_since_sim_swap", kind="since", types=("SIM_SWAP",), key=CUSTOMER)
_f("f.new_device", kind="latest", types=("DEVICE_CHANGE",), key=CUSTOMER, field="new_device_id")
_f("f.out_cnt_60m", kind="count", types=OUT_TYPES, key=ACCOUNT, minutes=60)
for _n in (10, 15, 20, 25, 30):
    _f(f"f.out_count_{_n}m", kind="count", types=OUT_TYPES, key=ACCOUNT, minutes=_n)
_f("f.out_new_sum_90m", kind="sum", types=("TRANSFER",), key=ACCOUNT, minutes=90, filt=_first_seen_missing,
   filt_text="whose event.counterparty.first_seen is missing or null")
_f("f.out_sum_30m_inc", kind="sum", types=OUT_TYPES, key=ACCOUNT, minutes=30, current=True)
for _n in (15, 30, 60, 90):
    _f(f"f.out_sum_{_n}m", kind="sum", types=OUT_TYPES, key=ACCOUNT, minutes=_n)
_f("f.payers_60m", kind="distinct", types=("TRANSFER",), key=PAYEE, minutes=60, field="account_id")
_f("f.senders_15m", kind="distinct", types=("TRANSFER",), key=PAYEE, minutes=15, current=True, field="account_id")
_f("f.senders_to_cp_60m", kind="distinct", types=("TRANSFER",), key=PAYEE, minutes=60, current=True,
   field="account_id")
_f("f.small_card_10m", kind="count", types=("CARD_TXN",), key=CARD, minutes=10,
   filt=_amount_at_most(100), filt_text="whose event.amount is at most 100")
_f("f.tr_max_60m", kind="max", types=("TRANSFER",), key=ACCOUNT, minutes=60)


def _matches(f: Feature, ev: Event, key_val: Any) -> bool:
    return ev.type in f.types and same_value(ev.get(f.key), key_val) and (f.filt is None or f.filt(ev))


def compute_feature(name: str, ev: Event, history: list[Event]) -> Any:
    f = FEATURES.get(name)
    if f is None:
        return MISSING
    key_val = ev.get(f.key)
    if key_val is MISSING:  # the current event has no value at the key
        return MISSING

    if f.kind in ("latest", "since"):
        for past in reversed(history):
            if _matches(f, past, key_val):
                if f.kind == "latest":
                    return past.get(f.field)
                return whole_minutes(past.ts, ev.ts)
        return MISSING

    lo = ev.ts - timedelta(minutes=f.minutes)
    hits = [p for p in history if lo <= p.ts <= ev.ts and _matches(f, p, key_val)]
    if f.current and ev.type in f.types and (f.filt is None or f.filt(ev)):
        hits.append(ev)

    if f.kind == "count":
        return len(hits)
    if f.kind == "distinct":
        values = set()
        for h in hits:
            v = h.get(f.field)
            kind = json_kind(v)
            if kind is not None:
                values.add((kind, v))
        return len(values)
    amounts = [a for a in (h.get("amount") for h in hits) if json_kind(a) == "num"]
    if f.kind == "sum":
        return sum(amounts)
    if f.kind == "max":
        return max(amounts) if amounts else MISSING
    raise ValueError(f"unknown feature kind {f.kind}")


# --------------------------------------------------------------------------- built-in facts

BUILTINS: dict[str, str] = {  # name -> JSON type, for the keyword table
    "account.balance": "integer",
    "txn.hour": "integer",
    "txn.geo_is_home": "boolean",
    "txn.amount_pct_of_monthly_avg": "integer",
    "counterparty.is_new": "boolean",
    "counterparty.first_seen_days": "integer",
    "counterparty.confirmed_fraud": "boolean",
    "counterparty.mins_since_beneficiary_add": "integer",
}


def compute_builtin(name: str, ev: Event, state: "NightState") -> Any:
    out = ev.type in MONEY_OUT
    if name == "account.balance":
        acct = state.accounts.get(ev.get("account_id")) if out else None
        return acct.available if acct is not None else MISSING
    if name == "txn.hour":
        return ev.ts.hour if out else MISSING
    if name == "txn.geo_is_home":
        if not out:
            return MISSING
        geo, home = ev.get("geo"), ev.get("customer.home_geo")
        if json_kind(geo) != "str" or json_kind(home) != "str":
            return MISSING
        return geo == home
    if name == "txn.amount_pct_of_monthly_avg":
        if not out:
            return MISSING
        amount, avg = ev.get("amount"), ev.get("customer.avg_monthly_out")
        if json_kind(amount) != "num" or json_kind(avg) != "num":
            return MISSING
        return (amount * 100) // max(1, avg)

    if ev.type != "TRANSFER" or name not in BUILTINS:
        return MISSING
    if name == "counterparty.is_new":
        return ev.get("counterparty.first_seen") is MISSING
    if name == "counterparty.first_seen_days":
        first = parse_date(ev.get("counterparty.first_seen"))
        return MISSING if first is None else (ev.ts.date() - first).days
    payee = ev.get("counterparty.account_id")
    if payee is MISSING:
        return MISSING
    if name == "counterparty.confirmed_fraud":
        return payee in state.fraud_payees
    # counterparty.mins_since_beneficiary_add
    customer = ev.get("customer.id")
    for past in reversed(state.history):
        if (past.type == "BENEFICIARY_ADD"
                and same_value(past.get("customer.id"), customer)
                and same_value(past.get("beneficiary.account_id"), payee)):
            return whole_minutes(past.ts, ev.ts)
    return MISSING


def is_reportable(name: str) -> bool:
    """Facts that belong in a response's `facts`: built-ins and features (never event.*)."""
    return name in BUILTINS or name in FEATURES


class FactContext:
    """Lazily computes and memoizes every fact one event's rules read."""

    __slots__ = ("ev", "state", "_cache")

    def __init__(self, ev: Event, state: "NightState"):
        self.ev = ev
        self.state = state
        self._cache: dict[str, Any] = {}

    def get(self, name: str) -> Any:
        if name in self._cache:
            return self._cache[name]
        if name.startswith("event."):
            value = self.ev.get(name[len("event."):])
        elif name in BUILTINS:
            value = compute_builtin(name, self.ev, self.state)
        elif name in FEATURES:
            value = compute_feature(name, self.ev, self.state.history)
        else:
            value = MISSING  # anything the keyword table does not define
        self._cache[name] = value
        return value

    def report(self, name: str) -> Any:
        value = self.get(name)
        return None if value is MISSING else value
