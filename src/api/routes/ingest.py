"""POST /api/v1/ingest — trigger a background re-ingestion."""

from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks

from src.ingestion.run import main as run_ingestion_main
from src.schemas.api import IngestionResponse

router = APIRouter(prefix="/api/v1", tags=["ingestion"])
log = logging.getLogger("ingest-route")


async def _run_ingestion_bg() -> None:
    """Wrapper so background-task exceptions are logged, not silently lost."""
    try:
        await run_ingestion_main()
    except Exception:  # noqa: BLE001 — background; nothing to surface to the user
        log.exception("background ingestion failed")


@router.post("/ingest", response_model=IngestionResponse, status_code=202)
async def trigger_ingestion(background_tasks: BackgroundTasks) -> IngestionResponse:
    """Schedule a re-ingestion of SeaweedFS + MongoDB into the Memory engine.

    Returns immediately with 202 Accepted. Progress is visible in the
    server logs; idempotency is not guaranteed (running twice will
    re-index the same docs as new vectors).
    """
    background_tasks.add_task(_run_ingestion_bg)
    return IngestionResponse(
        status="ingestion_started",
        message="Re-ingestion running in the background; check server logs for completion.",
    )
