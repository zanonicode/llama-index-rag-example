"""Integration tests for the FastAPI HTTP surface.

Run with `make serve` (or `docker compose up app`) on :8000 first.
"""

from __future__ import annotations

import httpx
import pytest

BASE_URL = "http://localhost:8000"


@pytest.mark.integration
class TestAPI:
    async def test_health_endpoint(self) -> None:
        async with httpx.AsyncClient() as client:
            r = await client.get(f"{BASE_URL}/health", timeout=10.0)
            assert r.status_code == 200
            data = r.json()
            assert data["status"] in {"healthy", "degraded"}
            assert "services" in data
            assert "uptime_seconds" in data

    async def test_query_endpoint(self) -> None:
        async with httpx.AsyncClient(timeout=60.0) as client:
            r = await client.post(
                f"{BASE_URL}/api/v1/query",
                json={"question": "How many customers do we have?"},
            )
            assert r.status_code == 200
            data = r.json()
            assert "answer" in data
            assert "sources_consulted" in data
            assert data["processing_time_ms"] > 0

    async def test_query_with_sources_filter(self) -> None:
        async with httpx.AsyncClient(timeout=60.0) as client:
            r = await client.post(
                f"{BASE_URL}/api/v1/query",
                json={
                    "question": "Who owns the billing pipeline?",
                    "sources": ["brain"],
                },
            )
            assert r.status_code == 200
            data = r.json()
            assert all(s["source"] == "brain" for s in data["sources_consulted"])

    async def test_invalid_request_returns_422(self) -> None:
        async with httpx.AsyncClient() as client:
            r = await client.post(
                f"{BASE_URL}/api/v1/query",
                json={"wrong_field": "test"},
                timeout=10.0,
            )
            assert r.status_code == 422

    async def test_ingest_endpoint_returns_202(self) -> None:
        async with httpx.AsyncClient() as client:
            r = await client.post(f"{BASE_URL}/api/v1/ingest", timeout=10.0)
            assert r.status_code == 202
            data = r.json()
            assert data["status"] == "ingestion_started"
