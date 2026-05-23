"""HTTP-layer request/response models — the FastAPI contract."""

from datetime import UTC, datetime
from typing import Optional

from pydantic import BaseModel, Field


def _utc_now() -> datetime:
    return datetime.now(UTC)


class QueryRequest(BaseModel):
    """Request body for POST /query."""

    question: str = Field(
        description="The natural language question to ask the Knowledge Hub",
        json_schema_extra={
            "examples": [
                "How many enterprise customers do we have?",
                "What is the data retention policy for PII?",
                "Which team owns the orders table?",
                "How much revenue do enterprise customers generate, and what pipelines process their data?",
            ]
        },
    )
    sources: Optional[list[str]] = Field(
        default=None,
        description=(
            "Optionally restrict to specific sources: 'ledger', 'memory', 'brain'. "
            "None means the router picks."
        ),
        json_schema_extra={"examples": [None, ["ledger"], ["ledger", "brain"]]},
    )
    include_metadata: bool = Field(
        default=True,
        description="Whether to include sub-questions, SQL/Cypher queries, and source details",
    )


class SourceDetail(BaseModel):
    """Details about a specific source that was consulted."""

    source: str = Field(description="Engine name: ledger, memory, or brain")
    data_store: str = Field(description="Underlying store: postgresql, qdrant, or neo4j")
    query_used: str = Field(description="The actual query executed (SQL, vector search, or Cypher)")
    result_summary: str = Field(description="Summary of what this source returned")
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Per-source confidence, [0, 1]",
    )


class QueryResponse(BaseModel):
    """Response body for POST /query."""

    question: str = Field(description="The original question, echoed back")
    answer: str = Field(description="Synthesized answer combining all sources")
    sub_questions: list[str] = Field(
        default_factory=list,
        description="How the original question was decomposed by the router",
    )
    sources_consulted: list[SourceDetail] = Field(
        description="Per-source details: which store, what query, what it returned",
    )
    recommendation: Optional[str] = Field(
        default=None,
        description="Actionable recommendation derived from the answer, if applicable",
    )
    processing_time_ms: float = Field(description="End-to-end processing time in milliseconds")
    timestamp: datetime = Field(
        default_factory=_utc_now,
        description="UTC timestamp the response was generated",
    )


class HealthResponse(BaseModel):
    """Response body for GET /health."""

    status: str = Field(default="healthy", description="Overall service status")
    services: dict[str, str] = Field(
        description="Per-service status: postgres, mongo, qdrant, neo4j, seaweedfs",
    )
    uptime_seconds: float = Field(description="Process uptime in seconds")
    version: str = Field(description="Application version (e.g. from pyproject.toml)")


class IngestionResponse(BaseModel):
    """Response body for POST /api/v1/ingest — accepts the job and returns immediately."""

    status: str = Field(description="Job lifecycle status, e.g. 'ingestion_started'")
    message: str = Field(description="Human-readable description of what was scheduled")


__all__ = [
    "QueryRequest",
    "SourceDetail",
    "QueryResponse",
    "HealthResponse",
    "IngestionResponse",
]
