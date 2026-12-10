"""Compiler pieces that need no LLM: seeds, outcome regex, deterministic verifier, normalization."""
from __future__ import annotations

from app.compiler.outcome import parse_outcome
from app.compiler.seed import SEED_RULES
from app.compiler.service import extract_json, normalize
from app.compiler.verify import verify


def _night0_texts(night0) -> list[str]:
    texts = []
    for d in night0["deliveries"]:
        ev = d["event"]
        spec = ev.get("config", {}).get("rules") if ev["type"] == "SESSION_START" else ev.get("rules")
        if spec:
            texts += [r["text"] for r in spec["rules"]]
    return texts


def test_seed_texts_are_byte_exact(night0):
    texts = _night0_texts(night0)
    assert len(texts) == 3
    for t in texts:
        assert t in SEED_RULES


def test_verifier_accepts_official_translations():
    for text, comp in SEED_RULES.items():
        assert verify(text, comp, parse_outcome(text)) == [], text


def test_outcome_regex():
    o = parse_outcome("If X, decline it as an account takeover, freeze the account, and don't check any further rules.")
    assert (o.decision, o.reason, o.freeze, o.stop) == ("DECLINE", "ACCOUNT_TAKEOVER", True, True)
    o = parse_outcome("If Y, hold it for the analysts as mule activity, and keep checking the rest.")
    assert (o.decision, o.reason, o.freeze, o.stop) == ("HOLD", "MULE_ACTIVITY", False, False)
    o = parse_outcome('If the memo mentions "decline", hold it as card testing.')
    assert o.decision == "HOLD"  # quoted words are data, not outcome words


def test_verifier_catches_wrong_numbers_and_facts():
    text = next(iter(SEED_RULES))
    comp = {
        "when": {"all": [{"fact": "f.mins_since_sim_swap", "op": "lte", "value": 61},
                         {"fact": "f.made_up", "op": "eq", "value": True}]},
        "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True},
        "stop": True,
    }
    errors = verify(text, comp, parse_outcome(text))
    assert any("61" in e for e in errors)
    assert any("f.made_up" in e for e in errors)
    assert any("50000" in e for e in errors)


def test_verifier_requires_quoted_strings():
    text = 'If the memo contains "lottery", hold it as a social engineering scam, and keep checking the rest.'
    good = {"when": {"fact": "event.memo", "op": "contains_any", "value": ["lottery"]},
            "then": {"decision": "HOLD", "reason": "SOCIAL_ENGINEERING_SCAM", "freeze": False}, "stop": False}
    assert verify(text, good, parse_outcome(text)) == []
    bad = dict(good, when={"fact": "event.memo", "op": "contains_any", "value": ["Lottery"]})
    assert verify(text, bad, parse_outcome(text))


def test_extract_and_normalize():
    raw = 'Here you go:\n```json\n{"when": {"all": []}, "then": {"decision": "HOLD", "reason": "MULE_ACTIVITY"}, "stop": false}\n```'
    obj = extract_json(raw)
    assert obj is not None
    text = "Decline it as mule activity and freeze the account."
    comp = normalize(obj, parse_outcome(text))
    assert comp["then"] == {"decision": "DECLINE", "reason": "MULE_ACTIVITY", "freeze": True}
