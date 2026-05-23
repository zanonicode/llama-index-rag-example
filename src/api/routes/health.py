"""GET /health — per-service connectivity probe."""

from __future__ import annotations

import asyncio
import logging
import time

import httpx
import psycopg2
from fastapi import APIRouter, Request
from neo4j import GraphDatabase
from neo4j.exceptions import Neo4jError
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from src.engines.config import EngineConfig
from src.schemas.api import HealthResponse

router = APIRouter(tags=["health"])
log = logging.getLogger("health")

_PROBE_TIMEOUT_S = 5.0
# Overall status is "healthy" only when every CRITICAL service is up.
# Mongo and SeaweedFS are supporting services — their downtime degrades
# the system but doesn't make the API unusable.
_CRITICAL_SERVICES = {"postgres", "qdrant", "neo4j"}


def _check_postgres(config: EngineConfig) -> str:
    try:
        conn = psycopg2.connect(
            host=config.postgres_host,
            port=config.postgres_port,
            dbname=config.postgres_db,
            user=config.postgres_user,
            password=config.postgres_password,
            connect_timeout=int(_PROBE_TIMEOUT_S),
        )
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        finally:
            conn.close()
        return "healthy"
    except Exception as exc:  # noqa: BLE001 — health checks never raise
        log.warning("postgres probe failed: %s", exc)
        return "unhealthy"


def _check_mongo() -> str:
    # Mongo creds aren't in EngineConfig (it's only used by ingestion); read
    # from the env-derived defaults via a fresh client.
    try:
        client = MongoClient(host="localhost", port=27017, serverSelectionTimeoutMS=int(_PROBE_TIMEOUT_S * 1000))
        try:
            client.admin.command("ping")
        finally:
            client.close()
        return "healthy"
    except PyMongoError as exc:
        log.warning("mongo probe failed: %s", exc)
        return "unhealthy"


def _check_qdrant(config: EngineConfig) -> str:
    url = f"http://{config.qdrant_host}:{config.qdrant_port}/healthz"
    try:
        r = httpx.get(url, timeout=_PROBE_TIMEOUT_S)
        return "healthy" if r.status_code == 200 else "unhealthy"
    except httpx.HTTPError as exc:
        log.warning("qdrant probe failed: %s", exc)
        return "unhealthy"


def _check_neo4j(config: EngineConfig) -> str:
    try:
        driver = GraphDatabase.driver(
            config.neo4j_uri,
            auth=(config.neo4j_user, config.neo4j_password),
            connection_timeout=_PROBE_TIMEOUT_S,
        )
        try:
            with driver.session() as session:
                session.run("RETURN 1").consume()
        finally:
            driver.close()
        return "healthy"
    except Neo4jError as exc:
        log.warning("neo4j probe failed: %s", exc)
        return "unhealthy"
    except Exception as exc:  # noqa: BLE001 — covers ServiceUnavailable, auth errors, etc.
        log.warning("neo4j probe failed: %s", exc)
        return "unhealthy"


def _check_seaweedfs() -> str:
    url = "http://localhost:9333/cluster/status"
    try:
        r = httpx.get(url, timeout=_PROBE_TIMEOUT_S)
        return "healthy" if r.status_code == 200 else "degraded"
    except httpx.HTTPError as exc:
        log.warning("seaweedfs probe failed: %s", exc)
        return "degraded"


@router.get("/health", response_model=HealthResponse)
async def health_check(request: Request) -> HealthResponse:
    """Probe each connected service in parallel and report per-service status."""
    config: EngineConfig = request.app.state.config

    # Run each probe in a thread (the drivers are sync) and bound them with wait_for.
    async def _bounded(name: str, fn, *args) -> tuple[str, str]:
        try:
            status = await asyncio.wait_for(
                asyncio.to_thread(fn, *args), timeout=_PROBE_TIMEOUT_S
            )
        except asyncio.TimeoutError:
            status = "unhealthy"
        return name, status

    results = await asyncio.gather(
        _bounded("postgres", _check_postgres, config),
        _bounded("mongo", _check_mongo),
        _bounded("qdrant", _check_qdrant, config),
        _bounded("neo4j", _check_neo4j, config),
        _bounded("seaweedfs", _check_seaweedfs),
    )
    services = dict(results)

    overall = (
        "healthy"
        if all(services.get(s) == "healthy" for s in _CRITICAL_SERVICES)
        else "degraded"
    )

    started_at: float = request.app.state.started_at
    return HealthResponse(
        status=overall,
        services=services,
        uptime_seconds=time.monotonic() - started_at,
        version=request.app.version,
    )
