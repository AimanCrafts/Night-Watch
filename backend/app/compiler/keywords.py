"""The keyword table (Rule Language §2) as data: the verifier's whitelist and the prompt's table.

Feature meanings are generated from engine.features.FEATURES, so what the LLM is told a
feature means is exactly what the engine computes.
"""
from __future__ import annotations

from ..engine.features import BUILTINS, FEATURES, OUT_TYPES, Feature

EVENT_TYPES: list[tuple[str, str, str]] = [
    ("LOGIN", "login", "The customer tried to log in, on a device, from a place; success says whether it worked."),
    ("DEVICE_CHANGE", "device change", "The customer moved the account from an old device to a new one."),
    ("SIM_SWAP", "SIM swap", "The customer's SIM card was replaced."),
    ("PASSWORD_RESET", "password reset", "The customer's password was reset, by a method such as SMS_OTP or CALL_CENTER."),
    ("BENEFICIARY_ADD", "beneficiary add", "The customer saved a new payee (beneficiary)."),
    ("TRANSFER", "transfer", "Money sent from the customer's account to a payee account, at this bank or another, over a rail."),
    ("MFS_CASHOUT", "MFS cash-out", "Cash taken out of the customer's account through a mobile financial services agent."),
    ("CARD_TXN", "card payment", "A payment with the customer's card at a merchant, online or at a point of sale."),
    ("BILL_PAY", "bill payment", "A bill paid from the customer's account (electricity, gas, ...)."),
    ("SALARY_CREDIT", "salary credit", "Salary paid into the customer's account."),
    ("REMITTANCE_IN", "incoming remittance", "Money sent into the customer's account from abroad."),
    ("ANALYST_VERDICT", "analyst verdict", "The bank's analysts' verdict (FRAUD or LEGIT) on an earlier event."),
]

EVENT_FIELDS: list[tuple[str, str, str]] = [
    ("event.type", "string", "The event type, one of the event type keywords above."),
    ("event.amount", "integer", "The amount in whole Taka (money events)."),
    ("event.account_id", "string", "The customer's own account at the bank (money events)."),
    ("event.customer.id", "string", "The customer."),
    ("event.customer.segment", "string", "The customer's segment: STUDENT, SALARIED, BUSINESS, ELDERLY, EXPAT_FAMILY or GENERAL."),
    ("event.customer.age_band", "string", "The customer's age band: 18-25, 26-35, 36-45, 46-59 or 60+."),
    ("event.customer.account_age_days", "integer", "Days since the customer's account was opened."),
    ("event.customer.last_active_days", "integer", "Days since the customer was last active before tonight."),
    ("event.customer.avg_monthly_out", "integer", "The customer's average monthly outgoing amount in Taka."),
    ("event.customer.home_geo", "string", "The customer's usual city or district."),
    ("event.geo", "string", "Where this event was made (transfer, MFS cash-out, login)."),
    ("event.device_id", "string", "The device used (transfer, login, password reset)."),
    ("event.rail", "string", "The transfer rail: NPSB, BEFTN, RTGS or INTERNAL."),
    ("event.memo", "string", "Free text the customer wrote on a transfer or MFS cash-out; may be absent or null."),
    ("event.counterparty.account_id", "string", "The payee's account (transfer)."),
    ("event.counterparty.bank", "string", "The payee's bank (transfer)."),
    ("event.counterparty.name", "string", "The payee's name (transfer)."),
    ("event.counterparty.first_seen", "string", "The date this customer first paid this payee, or null if never (transfer)."),
    ("event.agent_id", "string", "The MFS agent who paid the cash out."),
    ("event.card_id", "string", "The card used (card payment)."),
    ("event.merchant.id", "string", "The merchant (card payment)."),
    ("event.merchant.category", "string", "What the merchant sells, e.g. GROCERY (card payment)."),
    ("event.merchant.country", "string", "The merchant's country, e.g. BD (card payment)."),
    ("event.entry_mode", "string", "How the card was used: ONLINE or POS."),
    ("event.biller_category", "string", "What kind of bill, e.g. ELECTRICITY (bill payment)."),
    ("event.source", "string", "Who paid the salary (salary credit)."),
    ("event.source_country", "string", "Where the remittance came from (incoming remittance)."),
    ("event.success", "boolean", "Whether the login worked (login)."),
    ("event.old_device_id", "string", "The device before the change (device change)."),
    ("event.new_device_id", "string", "The device after the change (device change)."),
    ("event.method", "string", "How the password was reset, e.g. SMS_OTP or CALL_CENTER (password reset)."),
    ("event.beneficiary.account_id", "string", "The account saved as a payee (beneficiary add)."),
    ("event.beneficiary.bank", "string", "The saved payee's bank (beneficiary add)."),
    ("event.beneficiary.name", "string", "The saved payee's name (beneficiary add)."),
    ("event.ref_seq", "integer", "The seq of the earlier event the verdict is about (analyst verdict)."),
    ("event.verdict", "string", "FRAUD or LEGIT (analyst verdict)."),
]

BUILTIN_MEANINGS: dict[str, str] = {
    "account.balance": "What the customer could still spend from account_id just before this event. Money-out events only.",
    "txn.hour": "The hour a clock in Dhaka showed when the event happened, 0-23. Money-out events only.",
    "txn.geo_is_home": "Whether geo is exactly customer.home_geo. Money-out events that carry a geo; missing on the others.",
    "txn.amount_pct_of_monthly_avg": "floor(amount x 100 / max(1, avg_monthly_out)). Money-out events only.",
    "counterparty.is_new": "Whether this is a transfer to a payee this customer has never paid before: first_seen is null. Transfers only; missing on every other event.",
    "counterparty.first_seen_days": "How many days ago, counted on a calendar in Dhaka, the customer first paid this payee. Missing if first_seen is null. Transfers only.",
    "counterparty.confirmed_fraud": "Whether the bank's analysts have confirmed this payee as a fraudster (a FRAUD verdict on an earlier transfer to it). Transfers only.",
    "counterparty.mins_since_beneficiary_add": "Full minutes that had passed, when this event happened, since this customer last added this payee as a beneficiary (beneficiary.account_id equal to counterparty.account_id). Missing if never. Transfers only.",
}

_TYPE_PLAIN = {k: plain for k, plain, _ in EVENT_TYPES}
_PLURAL = {
    "LOGIN": "logins", "DEVICE_CHANGE": "device changes", "SIM_SWAP": "SIM swaps",
    "PASSWORD_RESET": "password resets", "BENEFICIARY_ADD": "beneficiary adds", "TRANSFER": "transfers",
    "MFS_CASHOUT": "MFS cash-outs", "CARD_TXN": "card payments", "BILL_PAY": "bill payments",
}
_KEY_PLAIN = {
    "account_id": "the same account (account_id)",
    "customer.id": "the same customer (customer.id)",
    "card_id": "the same card (card_id)",
    "device_id": "the same device (device_id)",
    "counterparty.account_id": "the same payee account (counterparty.account_id)",
}


def _types_text(types: tuple[str, ...]) -> str:
    words = [_PLURAL[t] for t in types]
    joined = words[0] if len(words) == 1 else ", ".join(words[:-1]) + " or " + words[-1]
    return f"{joined} ({', '.join(types)})"


def describe_feature(f: Feature) -> str:
    types = _types_text(f.types)
    key = _KEY_PLAIN[f.key]
    filt = f" {f.filt_text}" if f.filt_text else ""
    window = (f", whose time is in the {f.minutes} minutes before this event (both ends of the window included)"
              if f.minutes is not None else "")
    current = " The current event also counts if it qualifies." if f.current else " The current event does not count."
    if f.kind == "count":
        return f"Number of earlier {types} of {key}{filt}{window}.{current} 0 if none."
    if f.kind == "distinct":
        return (f"Number of different values of event.{f.field} (values of different types differ) among the earlier "
                f"{types} of {key}{window}.{current} 0 if none.")
    if f.kind == "sum":
        return (f"Sum of event.amount over the earlier {types} of {key}{filt}{window}; events without event.amount "
                f"are skipped.{current} 0 if none.")
    if f.kind == "max":
        return f"Largest event.amount among the earlier {types} of {key}{window}.{current} Missing if none."
    if f.kind == "latest":
        return (f"The event.{f.field} of the latest earlier event among the {types} of {key}. "
                f"Missing if there is none, or if that event has no event.{f.field}.")
    if f.kind == "since":
        return (f"Whole minutes, rounded down, from the latest earlier event among the {types} of {key}{filt} "
                f"to this event. Missing if there is none.")
    raise ValueError(f.kind)


def feature_type(f: Feature) -> str:
    return "string" if f.kind == "latest" else "integer"


EVENT_FIELD_NAMES = frozenset(k for k, _, _ in EVENT_FIELDS)
ALL_FACTS = EVENT_FIELD_NAMES | frozenset(BUILTINS) | frozenset(FEATURES)
OUTGOING_TYPES_TEXT = _types_text(OUT_TYPES)


def keyword_table_text() -> str:
    lines = ["EVENT TYPES (for event.type)"]
    lines += [f"- {k} ({plain}): {meaning}" for k, plain, meaning in EVENT_TYPES]
    lines += ["", "EVENT FIELDS (read from the current event; a field the event does not have is missing)"]
    lines += [f"- {k} [{typ}]: {meaning}" for k, typ, meaning in EVENT_FIELDS]
    lines += ["", "BUILT-IN FACTS"]
    lines += [f"- {k} [{BUILTINS[k]}]: {BUILTIN_MEANINGS[k]}" for k in BUILTINS]
    lines += ["", "FEATURES (computed from tonight's history; no other features exist)"]
    lines += [f"- {name} [{feature_type(f)}]: {describe_feature(f)}" for name, f in sorted(FEATURES.items())]
    return "\n".join(lines)
