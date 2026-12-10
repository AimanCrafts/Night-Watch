"""Restart recovery: reload compiled rules and replay every recent night from the journal."""
from __future__ import annotations

import logging
from itertools import groupby
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..engine.service import Engine

log = logging.getLogger("nightwatch.recovery")


async def recover(engine: "Engine") -> None:
    store = engine.store
    if not store.enabled:
        return
    engine.compiler.load(await store.load_compile_cache())
    rows = await store.load_journal(engine.settings.recovery_days)
    restored = 0
    for session_id, group in groupby(rows, key=lambda r: r["session_id"]):
        try:
            if engine.restore_night(list(group)) is not None:
                restored += 1
        except Exception:
            log.exception("could not restore night %s", session_id)
    log.info("recovered %d night(s) from %d journal row(s)", restored, len(rows))
