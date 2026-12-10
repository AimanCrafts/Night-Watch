"""Console API: token gate and read-only inspection of the live engine."""
from __future__ import annotations

import json

import httpx
from fastapi import FastAPI

from app.console.api import router
from app.devtools.replay import replay

from .conftest import make_engine


def _app(token: str | None):
    engine = make_engine(console_token=token)
    app = FastAPI()
    app.include_router(router)
    app.state.settings = engine.settings
    app.state.engine = engine
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    return engine, client


async def test_console_off_without_token():
    _, client = _app(None)
    async with client:
        assert (await client.get("/api/console/overview")).status_code == 404


async def test_console_rejects_wrong_token():
    _, client = _app("secret")
    async with client:
        assert (await client.get("/api/console/overview")).status_code == 401
        r = await client.get("/api/console/overview", headers={"Authorization": "Bearer nope"})
        assert r.status_code == 401


async def test_console_shows_night0(night0):
    engine, client = _app("secret")

    async def send(event):
        return await engine.handle(json.dumps(event).encode())

    await replay(night0, send)
    auth = {"Authorization": "Bearer secret"}
    async with client:
        overview = (await client.get("/api/console/overview", headers=auth)).json()
        assert overview["nights"] == 1 and overview["events"] == 7

        nights = (await client.get("/api/console/nights", headers=auth)).json()
        assert nights[0]["session_id"] == "S-014"
        assert nights[0]["decisions"] == {"APPROVE": 0, "HOLD": 1, "DECLINE": 0}

        d = (await client.get("/api/console/nights/S-014", headers=auth)).json()
        assert [e["seq"] for e in d["events"]] == [1, 2, 3, 4, 5, 6, 7]
        assert d["events"][5]["response"]["matched_rules"] == ["R-ATO-03"]
        assert d["accounts"][0]["available"] == 65000
        assert d["holds"][0]["status"] == "OPEN"
        assert [r["version"] for r in d["rulesets"]] == ["R-1", "R-2"]
        assert d["rulesets"][1]["live"] and all(r["status"] == "compiled" for r in d["rulesets"][1]["rules"])

        assert (await client.get("/api/console/nights/nope", headers=auth)).status_code == 404
        snap = (await client.get("/api/console/compiler", headers=auth)).json()
        assert {e["source"] for e in snap["entries"]} == {"seed"}
