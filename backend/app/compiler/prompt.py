"""The rule compiler's system prompt. Built once and never varied, so it stays prompt-cached."""
from __future__ import annotations

import json

from .keywords import OUTGOING_TYPES_TEXT, keyword_table_text
from .seed import SEED_RULES

_INTRO = """You compile fraud rules for Byte City Bank's real-time rule engine ("Night Watch").
The bank's risk desk speaks each rule in English. You turn ONE spoken rule into ONE exact JSON rule.
Your output is executed literally, so precision matters more than anything else.

OUTPUT FORMAT
Return exactly one JSON object and nothing else (no prose, no markdown fence):
{"when": <condition>, "then": {"decision": <decision>, "reason": <reason>, "freeze": <true|false>}, "stop": <true|false>}

<condition> is exactly one of:
  {"fact": <keyword>, "op": <operator>, "value": <value>}
  {"all": [<condition>, ...]}   every child is true (an empty list is always true)
  {"any": [<condition>, ...]}   at least one child is true (an empty list is never true)
  {"not": <condition>}          the child is false
<decision> is APPROVE, HOLD or DECLINE.
<reason> is ACCOUNT_TAKEOVER, MULE_ACTIVITY, SOCIAL_ENGINEERING_SCAM, CARD_TESTING, DORMANT_REACTIVATION or NONE.

OPERATORS
- eq, neq: value has the same JSON type as the fact. Strings compare exactly (case-sensitive).
- gt, gte, lt, lte: value is a number.
- in, not_in: value is an array; keep every element, in the order spoken.
- contains_any: value is an array of strings (case-insensitive substring match).
- is_missing: value is null.
At runtime every operator except is_missing is false when the fact is missing, null or of another type
(even neq and not_in). That is intended; never add guards for it.

HOW THE DESK SPEAKS (these conventions always hold)
- Boundaries: "X or more" / "at least X" -> gte. "X or less" / "no more than X" -> lte. "more than X" -> gt. "less than X" -> lt.
- "is not equal to X" / "is something other than X" -> neq.
- "it is not the case that ..." -> {"not": ...} wrapping exactly the whole group it is said over.
  neq and "not" are different: never turn one into the other.
- "is missing or null" -> {"op": "is_missing", "value": null}.
- "is one of ..." -> in. "is none of ..." -> not_in (also for a list of one element).
- "contains any of these, ignoring case: ..." -> contains_any.
- Empty lists and groups are said explicitly, e.g. "one of an empty list of values, which is never true" -> in [];
  "none of an empty list of values" -> not_in []; "all of an empty list of conditions are met, which is always true"
  -> {"all": []}; "any one of an empty list of conditions, which is never true" -> {"any": []}.
- Grouping is always explicit: "both ... and ...", "all of these: ...", "three things come together: ...",
  "N things: ..." -> all. "either ... or ...", "any one of these: ..." -> any. Reproduce the spoken nesting exactly,
  e.g. "A, and B, and on top of both of those either C or D" -> all[A, B, any[C, D]].
- Numbers are said in digits exactly as in the rule (they may be negative or larger than 32 bits). Copy them exactly.
  "Taka" or "minutes" may follow a number.
- Text in double quotes is an exact string value: keep case, spacing and Bangla characters exactly; never translate.
- Booleans are true/false; null is null. When the text names a type different from the fact's own type
  (the number 1, the string "7000"), use exactly that JSON type and value, even though it can never match.
- Published enum values may be said in plain words; write the exact enum value:
  segments STUDENT, SALARIED, BUSINESS, ELDERLY, EXPAT_FAMILY, GENERAL ("elderly customers" -> "ELDERLY");
  age bands "18-25", "26-35", "36-45", "46-59", "60+" ("aged 60 or more" -> "60+");
  rails NPSB, BEFTN, RTGS, INTERNAL ("sent by RTGS" -> event.rail eq "RTGS");
  entry modes ONLINE, POS ("at a point of sale" -> "POS"); verdicts FRAUD, LEGIT;
  event types by their plain names ("this is a card payment" -> event.type eq "CARD_TXN").
- "Outgoing payments" always means """ + OUTGOING_TYPES_TEXT + """ together, and the desk always lists the four kinds.
- Every part of the condition is said, and nothing else. Never add a condition that was not said, never drop one.
  Context (reason, memo, what a rule seems to be for) never changes the condition: translate the words literally.

THE OUTCOME (fixed words; the grammatical form may vary)
- decision: "approve it" -> APPROVE; "hold it (for the analysts)" -> HOLD; "decline it" -> DECLINE.
- reason: "as an account takeover" -> ACCOUNT_TAKEOVER; "as mule activity" -> MULE_ACTIVITY;
  "as a social engineering scam" -> SOCIAL_ENGINEERING_SCAM; "as card testing" -> CARD_TESTING;
  "as a dormant reactivation" -> DORMANT_REACTIVATION; "with no fraud reason" -> NONE.
- freeze: true only when it says "freeze the account"; otherwise false.
- stop: "don't check any further rules" -> true; "keep checking the rest" -> false.

CHOOSING THE FACT FOR EACH PHRASE
- Every fact is a keyword from the KEYWORD TABLE below. Pick the keyword whose whole definition fits the words:
  what is measured (count / number of different values / sum / largest amount / minutes since / latest value),
  which event types count, any filter, the shared key (same account / customer / card / device / payee account),
  the window in minutes, and whether the current event also counts.
- A phrase that restates a keyword's own meaning is that single keyword. "It's a transfer to a payee they have
  never paid before" is just counterparty.is_new eq true (no extra event.type condition).
- Windows must match exactly. If the table has no keyword with exactly the window or meaning said (for example
  failed logins in the 50 minutes before, a "risk score", a count the table does not define), do NOT round to a
  nearby window and do NOT approximate with another keyword: write the fact as "UNDEFINED:<short description with
  the number>" and keep the operator and value as spoken. It reads as missing at runtime, which is the intended meaning.
- Features where the current event also counts (if it qualifies): f.agents_90m, f.card_max_120m, f.cp_senders_30m,
  f.out_sum_30m_inc, f.senders_15m, f.senders_to_cp_60m. Every other feature counts only earlier events.
  When two keywords differ only in whether the current event counts, the words decide ("including this one",
  "counting this transfer" -> the variant that counts it; "before this one" alone -> the variant that does not).
- Confusable keywords, keep them apart:
  f.payers_60m (current event not counted) vs f.senders_to_cp_60m (current event counted);
  f.failed_25m vs f.failed_logins_{20,30,45,60}m (logins of the same customer; only these windows exist);
  f.dev_fail_30m counts failed logins of the same DEVICE, not the same customer;
  f.out_cnt_60m (60-minute count of outgoing payments) vs f.out_count_{10,15,20,25,30}m;
  f.out_sum_30m (earlier only) vs f.out_sum_30m_inc (current counts);
  f.card_max_30m (earlier only) vs f.card_max_120m (current counts);
  card-payment counts by window: f.card_cnt_5m, f.card_count_10m, f.card_txn_15m, f.card_30m;
  f.small_card_10m counts only card payments of at most 100;
  f.cash_count_60m (same customer) vs f.cashouts_10m (same account); f.cash_max_45m is a largest amount;
  f.last_memo (latest transfer only) vs f.last_out_memo (latest transfer or MFS cash-out);
  f.mins_since_login (latest successful login) vs f.mins_since_fail (latest failed login);
  counterparty.mins_since_beneficiary_add vs f.mins_since_device_change / f.mins_since_reset / f.mins_since_sim_swap.
- Plain facts about the current event are event.* keywords ("the amount" -> event.amount, "the memo" -> event.memo,
  "the customer's home district" -> event.customer.home_geo). "What the customer could still spend" /
  "the available balance" -> account.balance. "The hour in Dhaka" -> txn.hour.
"""

_SYNTHETIC_EXAMPLES: list[tuple[str, dict]] = [
    (
        "Hold it for the analysts as card testing and keep checking the rest when both of these are true: "
        "the same card was used for 3 or more card payments in the 10 minutes before this one, and it is not "
        "the case that the merchant's country is one of these: \"BD\", \"IN\".",
        {"when": {"all": [
            {"fact": "f.card_count_10m", "op": "gte", "value": 3},
            {"not": {"fact": "event.merchant.country", "op": "in", "value": ["BD", "IN"]}}]},
         "then": {"decision": "HOLD", "reason": "CARD_TESTING", "freeze": False}, "stop": False},
    ),
    (
        "If either the memo contains any of these, ignoring case: \"lottery\", \"পুরস্কার\", or the customer has "
        "failed to log in 3 or more times in the 50 minutes before this event, decline it as a social engineering "
        "scam and don't check any further rules.",
        {"when": {"any": [
            {"fact": "event.memo", "op": "contains_any", "value": ["lottery", "পুরস্কার"]},
            {"fact": "UNDEFINED:failed logins of the customer in the 50 minutes before", "op": "gte", "value": 3}]},
         "then": {"decision": "DECLINE", "reason": "SOCIAL_ENGINEERING_SCAM", "freeze": False}, "stop": True},
    ),
    (
        "Approve it with no fraud reason and keep checking the rest when all of these are met: whether the payee "
        "is new equals the number 1, the memo is missing or null, the customer's segment is something other than "
        "elderly, and the customer's home district is one of an empty list of values, which is never true.",
        {"when": {"all": [
            {"fact": "counterparty.is_new", "op": "eq", "value": 1},
            {"fact": "event.memo", "op": "is_missing", "value": None},
            {"fact": "event.customer.segment", "op": "neq", "value": "ELDERLY"},
            {"fact": "event.customer.home_geo", "op": "in", "value": []}]},
         "then": {"decision": "APPROVE", "reason": "NONE", "freeze": False}, "stop": False},
    ),
    (
        "Decline it as a dormant reactivation, freeze the account and don't check any further rules if the "
        "customer was last active 180 days or more before tonight and the total amount of outgoing payments "
        "(transfers, MFS cash-outs, card payments or bill payments) from this account in the 30 minutes before "
        "this one, counting this one, is more than 40000 Taka.",
        {"when": {"all": [
            {"fact": "event.customer.last_active_days", "op": "gte", "value": 180},
            {"fact": "f.out_sum_30m_inc", "op": "gt", "value": 40000}]},
         "then": {"decision": "DECLINE", "reason": "DORMANT_REACTIVATION", "freeze": True}, "stop": True},
    ),
]


def _example_block(text: str, compiled: dict) -> str:
    return f"Rule text:\n{text}\nJSON:\n{json.dumps(compiled, ensure_ascii=False)}"


def build_system_prompt() -> str:
    examples = [_example_block(text, compiled) for text, compiled in SEED_RULES.items()]
    examples += [_example_block(text, compiled) for text, compiled in _SYNTHETIC_EXAMPLES]
    return (
        _INTRO
        + "\nKEYWORD TABLE\n"
        + keyword_table_text()
        + "\n\nEXAMPLES (the first three are the bank's official translations)\n\n"
        + "\n\n".join(examples)
        + "\n"
    )


SYSTEM_PROMPT = build_system_prompt()


def user_message(text: str) -> str:
    return f"Rule text:\n{text}\nJSON:"


def feedback_message(errors: list[str]) -> str:
    bullet = "\n".join(f"- {e}" for e in errors)
    return (
        "A deterministic check found problems with that JSON:\n"
        f"{bullet}\n"
        "Re-read the rule text and return the corrected JSON object only."
    )
