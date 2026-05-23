"""Pure unit tests for the Pydantic schemas — no infra, no network."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from src.schemas.api import (
    HealthResponse,
    QueryRequest,
    QueryResponse,
    SourceDetail,
)
from src.schemas.domain import (
    CustomerPlan,
    DependencyChain,
    OrderStatus,
    PipelineStatus,
    Severity,
)


class TestQueryRequest:
    def test_valid_full(self) -> None:
        req = QueryRequest(
            question="How many enterprise customers?",
            sources=["ledger"],
            include_metadata=True,
        )
        assert req.question.startswith("How many")
        assert req.sources == ["ledger"]
        assert req.include_metadata is True

    def test_valid_minimal(self) -> None:
        req = QueryRequest(question="ping?")
        assert req.sources is None
        assert req.include_metadata is True  # default

    def test_missing_question_raises(self) -> None:
        with pytest.raises(ValidationError):
            QueryRequest()  # type: ignore[call-arg]


class TestSourceDetail:
    def _base(self, **overrides):
        defaults = dict(
            source="ledger",
            data_store="postgresql",
            query_used="SELECT 1",
            result_summary="ok",
            confidence=0.5,
        )
        defaults.update(overrides)
        return SourceDetail(**defaults)

    def test_valid(self) -> None:
        sd = self._base()
        assert 0.0 <= sd.confidence <= 1.0

    def test_confidence_above_one_rejected(self) -> None:
        with pytest.raises(ValidationError):
            self._base(confidence=1.5)

    def test_confidence_below_zero_rejected(self) -> None:
        with pytest.raises(ValidationError):
            self._base(confidence=-0.01)


class TestQueryResponse:
    def test_with_sources(self) -> None:
        sd = SourceDetail(
            source="ledger",
            data_store="postgresql",
            query_used="SELECT count(*) FROM customers",
            result_summary="123 customers",
            confidence=0.9,
        )
        resp = QueryResponse(
            question="how many?",
            answer="123",
            sub_questions=["how many customers?"],
            sources_consulted=[sd],
            recommendation=None,
            processing_time_ms=42.0,
        )
        assert resp.timestamp.tzinfo is not None  # tz-aware default
        assert resp.sources_consulted[0].source == "ledger"


class TestEnums:
    def test_customer_plan_values(self) -> None:
        assert {p.value for p in CustomerPlan} == {"free", "pro", "enterprise"}

    def test_order_status_values(self) -> None:
        assert {s.value for s in OrderStatus} == {"pending", "completed", "failed", "refunded"}

    def test_pipeline_status_values(self) -> None:
        assert {s.value for s in PipelineStatus} == {"completed", "failed", "warning"}

    def test_severity_values(self) -> None:
        assert {s.value for s in Severity} == {"info", "warning", "critical"}


class TestDependencyChain:
    def test_empty_lists_valid(self) -> None:
        dc = DependencyChain(source="orders")
        assert dc.downstream_pipelines == []
        assert dc.downstream_tables == []
        assert dc.downstream_dashboards == []
        assert dc.impacted_teams == []


class TestHealthResponse:
    def test_accepts_arbitrary_service_names(self) -> None:
        h = HealthResponse(
            status="degraded",
            services={"postgres": "healthy", "weird-svc": "unhealthy", "x": "degraded"},
            uptime_seconds=10.0,
            version="1.0.0",
        )
        assert h.services["weird-svc"] == "unhealthy"


def test_timestamp_default_is_tz_aware() -> None:
    """Regression: utcnow() returns naive datetimes; we want UTC tz-aware."""
    resp = QueryResponse(
        question="q",
        answer="a",
        sources_consulted=[],
        processing_time_ms=1.0,
    )
    assert resp.timestamp.tzinfo is not None
    # Sanity: shouldn't be in the distant past
    assert (datetime.now(UTC) - resp.timestamp).total_seconds() < 5
