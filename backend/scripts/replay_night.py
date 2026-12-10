"""Replay a night file against a running engine and diff the answers.

    python scripts/replay_night.py https://<host> tests/data/night0.json
    python scripts/replay_night.py http://127.0.0.1:8000 night.json --keep-session

By default every event is moved to a fresh session id, so the same file can be replayed
against a live deployment repeatedly without hitting PAYLOAD_MISMATCH/duplicates.
Exit code 0 = every delivery matched.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.devtools.replay import replay, report, with_session  # noqa: E402


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("base_url")
    ap.add_argument("night_file")
    ap.add_argument("--keep-session", action="store_true", help="send the file's own session_id")
    ap.add_argument("--stagger", type=float, default=0.03, help="seconds between events of one burst")
    args = ap.parse_args()

    night = json.loads(Path(args.night_file).read_text(encoding="utf-8"))
    if not args.keep_session:
        night = with_session(night, f"S-replay-{uuid.uuid4().hex[:10]}")

    base = args.base_url.rstrip("/")
    async with httpx.AsyncClient(timeout=10.0) as client:
        health = await client.get(f"{base}/health")
        print(f"/health -> {health.status_code} {health.text}")

        async def send(event: dict) -> tuple[int, dict]:
            r = await client.post(f"{base}/decide", json=event)
            try:
                return r.status_code, r.json()
            except ValueError:
                return r.status_code, {"error": f"non-JSON response: {r.text[:200]}"}

        outcomes = await replay(night, send, stagger_s=args.stagger)
    print(report(outcomes))
    return 0 if all(not o.problems for o in outcomes) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
