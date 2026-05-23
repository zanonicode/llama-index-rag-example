"""POST /api/v1/query — the main RAG endpoint."""

from __future__ import annotations

import time

from fastapi import APIRouter, Request

from src.engines.router import RouterEngine
from src.schemas.api import QueryRequest, QueryResponse

router = APIRouter(prefix="/api/v1", tags=["query"])


@router.post("/query", response_model=QueryResponse)
async def query_knowledge_hub(payload: QueryRequest, request: Request) -> QueryResponse:
    """Query the DataOps Knowledge Hub.

    The router decides which engines to consult:

    - **Ledger** (PostgreSQL) — factual / numerical questions
    - **Memory** (Qdrant) — policies, procedures, historical events
    - **Brain** (Neo4j) — relationships, dependencies, lineage

    Cross-domain questions are decomposed into sub-questions and executed
    in parallel; the response includes per-engine `query_used` strings
    (SQL / Cypher / vector descriptor) for full transparency.
    """
    router_engine: RouterEngine = request.app.state.router

    t0 = time.perf_counter()
    synthesized, source_details = await router_engine.query(
        question=payload.question,
        sources=payload.sources,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000

    return QueryResponse(
        question=payload.question,
        answer=synthesized.answer,
        sub_questions=synthesized.sub_questions,
        sources_consulted=source_details,
        recommendation=synthesized.recommendation,
        processing_time_ms=round(elapsed_ms, 2),
    )
