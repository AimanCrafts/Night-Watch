"""Risk Desk console API: read-only inspection of the live engine (plus a test-compile box).

Not graded and never on the /decide path. Every route needs `Authorization: Bearer <CONSOLE_TOKEN>`;
without CONSOLE_TOKEN the whole console is switched off (404). Nothing here mutates engine state.
"""
from __future__ import annotations

import asyncio
import hmac
import time
from collections import Counter

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from ..compiler.llm import LLMError
from ..engine.rules import text_hash
from ..engine.sequencer import Night

router = APIRouter(prefix="/api/console")
_STARTED = time.time()


def require_token(request: Request) -> None:
    token = request.app.state.settings.console_token
    if not token:
        raise HTTPException(status_code=404)
    header = request.headers.get("authorization", "")
    given = header[7:] if header.lower().startswith("bearer ") else ""
    if not hmac.compare_digest(given.encode(), token.encode()):
        raise HTTPException(status_code=401, detail="bad console token")


def _engine(request: Request):
    return request.app.state.engine


def _summary(night: Night, now: float) -> dict:
    st = night.state
    decisions = Counter(st.decisions.values())
    return {
        "session_id": night.session_id,
        "created_at": night.created_at,
        "idle_s": round(now - night.last_activity, 1) if night.last_activity else None,
        "events": len(night.responses),
        "next_seq": night.next_seq,
        "buffered": sorted(night.buffer),
        "given_up": len(night.given_up),
        "ended": st.ended,
        "ruleset": st.ruleset.version if st.ruleset else None,
        "decisions": {d: decisions.get(d, 0) for d in ("APPROVE", "HOLD", "DECLINE")},
        "accounts": len(st.accounts),
        "frozen": sum(1 for a in st.accounts.values() if a.frozen),
        "open_holds": sum(1 for h in st.holds.values() if h.status == "OPEN"),
        "night_start": st.night_start.isoformat(),
        "night_end": st.night_end.isoformat(),
        "counters": dict(night.counters),
    }


def _rulesets(night: Night, compiler) -> list[dict]:
    st = night.state
    live_from = st.ruleset.from_seq if st.ruleset else None
    inflight = {h for h in getattr(compiler, "_inflight", {})}
    failed = set(getattr(compiler, "_failed_at", {}))
    out = []
    for seq in sorted(st.events):
        ev = st.events[seq]
        if ev.type not in ("SESSION_START", "RULES_UPDATE"):
            continue
        spec = ev.raw["config"]["rules"] if ev.type == "SESSION_START" else ev.raw["rules"]
        rules = []
        for r in sorted(spec.get("rules") or [], key=lambda r: (r.get("priority", 0), str(r.get("id")))):
            text = str(r.get("text", ""))
            h = text_hash(text)
            compiled = compiler.cache.get(h)
            enabled = r.get("enabled") is True
            if not enabled:
                status = "disabled"
            elif compiled is not None:
                status = "compiled"
            elif h in inflight:
                status = "compiling"
            elif h in failed:
                status = "failed"
            else:
                status = "missing"
            meta = compiler.meta.get(h) or {}
            rules.append({"id": r.get("id"), "priority": r.get("priority"), "enabled": enabled, "text": text,
                          "hash": h, "status": status, "compiled": compiled, "source": meta.get("source"),
                          "model": meta.get("model"), "trace": meta.get("trace", [])})
        default = spec.get("default") or {}
        out.append({"from_seq": seq, "version": spec.get("version"), "live": seq == live_from,
                    "default": {"decision": default.get("decision"), "reason": default.get("reason")},
                    "rules": rules})
    return out


@router.get("/overview", dependencies=[Depends(require_token)])
async def overview(request: Request) -> dict:
    engine = _engine(request)
    s = engine.settings
    nights = engine.nights.values()
    snap = engine.compiler.snapshot()
    return {
        "uptime_s": round(time.time() - _STARTED),
        "journal": engine.store.enabled,
        "llm": {"enabled": engine.compiler.has_llm, "provider": s.llm_provider, "model": s.llm_model,
                "fallback": s.llm_fallback_model, "race_after_s": s.llm_hedge_s, "timeout_s": s.llm_timeout_s,
                "effort": s.llm_effort},
        "budgets": {"compile_wait_s": s.compile_wait_s, "rule_wait_s": s.rule_wait_s,
                    "request_timeout_s": s.request_timeout_s},
        "nights": len(engine.nights),
        "events": sum(len(n.responses) for n in nights),
        "compile_cache": len(snap["entries"]),
        "compiling": len(snap["inflight"]),
        "failed_compiles": len(snap["failed"]),
    }


@router.get("/nights", dependencies=[Depends(require_token)])
async def nights(request: Request) -> list[dict]:
    engine = _engine(request)
    now = asyncio.get_running_loop().time()
    rows = [_summary(n, now) for n in engine.nights.values()]
    rows.sort(key=lambda r: r["created_at"], reverse=True)
    return rows


@router.get("/nights/{session_id}", dependencies=[Depends(require_token)])
async def night_detail(session_id: str, request: Request) -> dict:
    engine = _engine(request)
    night = engine.nights.get(session_id)
    if night is None:
        raise HTTPException(status_code=404, detail="unknown session")
    st = night.state
    now = asyncio.get_running_loop().time()

    events = []
    for seq in sorted(night.responses):
        stored = night.responses[seq]
        ev = st.events.get(seq)
        raw = ev.raw if ev is not None else None
        answered_at, ms = night.timings.get(seq, (None, None))
        events.append({
            "seq": seq,
            "type": raw.get("type") if raw else None,
            "ts": raw.get("ts") if raw else None,
            "account_id": raw.get("account_id") if raw else None,
            "amount": raw.get("amount") if raw else None,
            "status": stored.status,
            "response": stored.body,
            "event": raw,
            "answered_at": answered_at,
            "ms": round(ms, 1) if ms is not None else None,
        })

    capacity = sorted(st.hold_used.items())
    return {
        "summary": _summary(night, now),
        "events": events,
        "given_up": night.given_up,
        "accounts": [{"account_id": a.account_id, "customer_id": a.customer_id, "opening": a.opening,
                      "available": a.available, "frozen_at_seq": a.frozen_at_seq} for a in st.accounts.values()],
        "holds": [{"seq": h.seq, "account_id": h.account_id, "amount": h.amount, "receiver": h.receiver,
                   "bucket": h.bucket, "status": h.status, "resolved_by": h.resolved_by}
                  for h in sorted(st.holds.values(), key=lambda h: h.seq)],
        "hold_capacity": [{"bucket": b, "used": used, "cap": st.hold_cap} for b, used in capacity],
        "fraud_payees": sorted(st.fraud_payees),
        "rulesets": _rulesets(night, engine.compiler),
    }


@router.get("/compiler", dependencies=[Depends(require_token)])
async def compiler_state(request: Request) -> dict:
    return _engine(request).compiler.snapshot()


@router.post("/compile", dependencies=[Depends(require_token)])
async def test_compile(request: Request) -> JSONResponse:
    try:
        body = await request.json()
    except ValueError:
        return JSONResponse({"error": "body must be JSON: {\"text\": \"...\"}"}, status_code=400)
    text = body.get("text") if isinstance(body, dict) else None
    if not isinstance(text, str) or not text.strip() or len(text) > 4000:
        return JSONResponse({"error": "text must be a non-empty string (max 4000 chars)"}, status_code=400)
    try:
        result = await _engine(request).compiler.try_compile(text.strip())
    except LLMError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)
    return JSONResponse(result)
