"""asyncpg pool + first-boot migration."""
from __future__ import annotations

import json
import logging
from pathlib import Path

from ..core.config import Settings
from .repo import NullStore, PgStore, Store

log = logging.getLogger("nightwatch.db")

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"


async def _init_connection(conn) -> None:
    # JSON(B) <-> Python objects both ways.
    for pg_type in ("json", "jsonb"):
        await conn.set_type_codec(pg_type, encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


async def _migrate(pool) -> None:
    async with pool.acquire() as conn:
        exists = await conn.fetchval("SELECT to_regclass('public.events') IS NOT NULL")
        if exists:
            return
        sql = (MIGRATIONS / "001_init.sql").read_text(encoding="utf-8")
        async with conn.transaction():
            await conn.execute(sql)  # no parameters: simple protocol runs the whole script
        log.info("applied migration 001_init.sql")


async def open_store(settings: Settings) -> Store:
    if not settings.database_url:
        log.warning("DATABASE_URL not set: running in memory only (no crash recovery)")
        return NullStore()
    import asyncpg

    pool = await asyncpg.create_pool(
        settings.database_url,
        min_size=settings.db_pool_min,
        max_size=settings.db_pool_max,
        init=_init_connection,
        server_settings={
            "lock_timeout": "2s",
            "statement_timeout": "4s",
            "idle_in_transaction_session_timeout": "5s",
            "synchronous_commit": "on",
        },
    )
    await _migrate(pool)
    return PgStore(pool)
