"""HTTP surface of the graded engine: GET /health and POST /decide.

Run with exactly ONE worker (all live night state is in this process):
    uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .compiler.service import CompilerService
from .console.api import router as console_router
from .core.config import Settings, load_settings
from .core.security import SecurityHeadersMiddleware
from .db.pool import open_store
from .db.recovery import recover
from .engine.service import Engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("nightwatch")


def build_llm(settings: Settings):
    if not settings.llm_enabled:
        return None
    try:
        if settings.llm_provider == "gemini":
            from .compiler.gemini import GeminiClient

            return GeminiClient(settings)
        from .compiler.llm import LLMClient

        return LLMClient(settings)
    except Exception as exc:  # no credentials etc.: seeded/cached rules still work
        log.error("LLM client unavailable (%s); only cached rule translations will be used", exc)
        return None


def build_compiler(settings: Settings, store, llm) -> CompilerService:
    persist = store.save_compile if store.enabled else None
    return CompilerService(settings, llm, persist)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    store = await open_store(settings)
    llm = build_llm(settings)
    engine = Engine(settings, build_compiler(settings, store, llm), store)
    await recover(engine)
    app.state.engine = engine
    app.state.settings = settings
    log.info("NightWatch Sentinel ready (journal=%s, llm=%s)", store.enabled,
             f"{settings.llm_provider}:{settings.llm_model} (fallback {settings.llm_fallback_model})"
             if llm is not None else "off")
    try:
        yield
    finally:
        if hasattr(llm, "aclose"):
            await llm.aclose()
        await store.close()


app = FastAPI(title="NightWatch Sentinel", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SecurityHeadersMiddleware)


def _add_cors(application: FastAPI) -> None:
    origins = load_settings().cors_origins
    if origins:  # the Risk Desk console only; /decide needs no CORS (server-to-server)
        from fastapi.middleware.cors import CORSMiddleware

        application.add_middleware(CORSMiddleware, allow_origins=list(origins), allow_credentials=True,
                                   allow_methods=["GET", "POST"], allow_headers=["Content-Type", "X-CSRF-Token"])


_add_cors(app)
app.include_router(console_router)


def _mount_console(application: FastAPI) -> None:
    settings = load_settings()
    dist = Path(settings.console_dist) if settings.console_dist else None
    if not settings.console_token:
        log.info("console disabled (set CONSOLE_TOKEN to enable /console)")
        return
    if dist is None or not (dist / "index.html").is_file():
        log.warning("console enabled but no built frontend at %s (run: npm run build in frontend/)", dist)
        return
    application.mount("/console", StaticFiles(directory=dist, html=True), name="console")

    @application.get("/", include_in_schema=False)
    async def root() -> RedirectResponse:
        return RedirectResponse("/console/")


_mount_console(app)


@app.api_route("/health", methods=["GET", "HEAD"])
async def health() -> JSONResponse:
    return JSONResponse({"status": "ok"})


async def _read_body(request: Request, limit: int) -> bytes | None:
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        return None
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


@app.post("/decide")
async def decide(request: Request) -> JSONResponse:
    engine: Engine = request.app.state.engine
    body = await _read_body(request, engine.settings.max_body_bytes)
    if body is None:
        return JSONResponse({"error": "PAYLOAD_TOO_LARGE"}, status_code=413)
    status, payload = await engine.handle(body)
    return JSONResponse(payload, status_code=status)
