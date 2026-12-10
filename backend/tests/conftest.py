from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.compiler.service import CompilerService
from app.core.config import Settings
from app.db.repo import NullStore
from app.engine.service import Engine

DATA = Path(__file__).parent / "data"


def make_engine(**overrides) -> Engine:
    """In-memory engine, no LLM: only seeded / registered rule texts compile."""
    settings = Settings(llm_enabled=False, **overrides)
    return Engine(settings, CompilerService(settings, None), NullStore())


@pytest.fixture
def engine() -> Engine:
    return make_engine()


@pytest.fixture
def night0() -> dict:
    return json.loads((DATA / "night0.json").read_text(encoding="utf-8"))
