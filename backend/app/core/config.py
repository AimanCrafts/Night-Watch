"""Runtime settings, read from the environment once at startup (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# Default (primary, fallback) model per provider. The fallback is a different model on purpose.
PROVIDER_MODELS: dict[str, tuple[str, str]] = {
    "anthropic": ("claude-opus-5-5", "claude-sonnet-5-5"),
    "gemini": ("gemini-3.5-flash", "gemini-3.5-flash-lite"),
}


def load_env_file() -> None:
    """Local runs: read KEY=VALUE lines from the repo's .env (gitignored) without overriding the
    real environment. In Docker the variables come from compose and no .env is in the image."""
    root = Path(__file__).resolve().parents[3]
    for candidate in (root / ".env", root / "backend" / ".env"):
        if not candidate.is_file():
            continue
        for line in candidate.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            name, value = name.strip(), value.strip().strip('"').strip("'")
            if name and value and name not in os.environ:
                os.environ[name] = value
        return


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)
    return float(raw) if raw else default


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return int(raw) if raw else default


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if not raw:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    # Postgres journal. Empty = run purely in memory (state is lost on restart).
    database_url: str | None = None
    db_pool_min: int = 2
    db_pool_max: int = 10
    recovery_days: int = 4

    # Rule compiler (LLM). Keys are read by the clients from the environment
    # (ANTHROPIC_API_KEY / `ant auth login`, or GEMINI_API_KEY); they are never stored here.
    llm_enabled: bool = True
    llm_provider: str = "anthropic"  # anthropic | gemini
    llm_model: str = "claude-opus-5-5"
    llm_fallback_model: str | None = "claude-sonnet-5-5"
    llm_effort: str = "low"
    llm_timeout_s: float = 20.0
    llm_concurrency: int = 8
    llm_hedge_s: float = 0.0      # >0: start the fallback model in parallel if the primary is this slow

    # Time budgets (the grader's hard limit is 8 s per request).
    compile_wait_s: float = 6.0   # SESSION_START / RULES_UPDATE wait this long for compiles, then ACK
    rule_wait_s: float = 6.5      # a money event waits at most this long (from arrival) for a pending compile
    request_timeout_s: float = 7.6

    # Abuse / memory guards.
    max_body_bytes: int = 64 * 1024
    max_nights: int = 5000
    max_buffer_per_night: int = 200

    cors_origins: tuple[str, ...] = field(default_factory=tuple)

    # Risk Desk console (read-only inspection). Disabled unless CONSOLE_TOKEN is set.
    console_token: str | None = None
    console_dist: str | None = None   # built frontend (frontend/dist), served at /console


def load_settings() -> Settings:
    load_env_file()
    origins = tuple(o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip())
    provider = (os.getenv("LLM_PROVIDER") or "anthropic").strip().lower()
    if provider not in PROVIDER_MODELS:
        raise ValueError(f"LLM_PROVIDER must be one of {sorted(PROVIDER_MODELS)}")
    default_model, default_fallback = PROVIDER_MODELS[provider]
    fallback = os.getenv("LLM_FALLBACK_MODEL") or default_fallback
    return Settings(
        database_url=os.getenv("DATABASE_URL") or None,
        db_pool_min=_int("DB_POOL_MIN", 2),
        db_pool_max=_int("DB_POOL_MAX", 10),
        recovery_days=_int("RECOVERY_DAYS", 4),
        llm_enabled=_bool("LLM_ENABLED", True),
        llm_provider=provider,
        llm_model=os.getenv("LLM_MODEL") or default_model,
        llm_fallback_model=None if fallback.lower() == "none" else fallback,
        llm_effort=os.getenv("LLM_EFFORT", "low"),
        # Gemini normally answers in ~3 s but can stall under load: give up sooner so the fallback runs.
        llm_timeout_s=_float("LLM_TIMEOUT_S", 8.0 if provider == "gemini" else 20.0),
        llm_concurrency=_int("LLM_CONCURRENCY", 8),
        # Gemini's latency tail is long: race flash-lite after 3.5 s. Claude: fallback only on failure.
        llm_hedge_s=_float("LLM_HEDGE_S", 3.5 if provider == "gemini" else 0.0),
        compile_wait_s=_float("COMPILE_WAIT_S", 6.0),
        rule_wait_s=_float("RULE_WAIT_S", 6.5),
        request_timeout_s=_float("REQUEST_TIMEOUT_S", 7.6),
        max_body_bytes=_int("MAX_BODY_BYTES", 64 * 1024),
        max_nights=_int("MAX_NIGHTS", 5000),
        max_buffer_per_night=_int("MAX_BUFFER_PER_NIGHT", 200),
        cors_origins=origins,
        console_token=os.getenv("CONSOLE_TOKEN") or None,
        console_dist=os.getenv("CONSOLE_DIST") or str(Path(__file__).resolve().parents[3] / "frontend" / "dist"),
    )
