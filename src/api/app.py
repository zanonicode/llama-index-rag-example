"""FastAPI app factory — lifespan, middleware, routers, error handlers."""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from src.engines.config import EngineConfig
from src.engines.router import RouterEngine

APP_VERSION = "1.0.0"
APP_TITLE = "DataOps Knowledge Hub"
APP_DESCRIPTION = """
Enterprise RAG system over three cognitive domains:

- **Ledger** — PostgreSQL via Text-to-SQL (`NLSQLTableQueryEngine`)
- **Memory** — Qdrant via vector similarity search
- **Brain** — Neo4j via LLM-generated Cypher

Cross-domain questions are decomposed by the router, executed in parallel
across the three engines, and synthesized into a single Pydantic-validated
response.
"""

log = logging.getLogger("api")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Stand up the RouterEngine once at startup; release on shutdown."""
    config = EngineConfig()
    log.info("constructing RouterEngine (this opens DB + LLM clients)...")
    router = RouterEngine(config)
    app.state.router = router
    app.state.config = config
    app.state.started_at = time.monotonic()
    log.info("RouterEngine ready")
    try:
        yield
    finally:
        log.info("shutting down RouterEngine")
        router.close()


def create_app() -> FastAPI:
    app = FastAPI(
        title=APP_TITLE,
        version=APP_VERSION,
        description=APP_DESCRIPTION,
        lifespan=lifespan,
    )

    # CORS — open in dev; lock down before production.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Request logging middleware
    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        t0 = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        log.info(
            "%s %s → %d (%.2fms)",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
        return response

    # Global exception handlers
    @app.exception_handler(asyncio.TimeoutError)
    async def timeout_handler(_: Request, exc: asyncio.TimeoutError):  # noqa: ARG001
        return JSONResponse(
            status_code=504,
            content={"detail": "Upstream timed out while answering the question"},
        )

    @app.exception_handler(Exception)
    async def generic_handler(_: Request, exc: Exception):  # noqa: ARG001
        log.exception("unhandled error", exc_info=exc)
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error"},
        )

    # Register routers (imported here to avoid circular import at module load)
    from src.api.routes import health, ingest, query

    app.include_router(health.router)
    app.include_router(query.router)
    app.include_router(ingest.router)

    return app
