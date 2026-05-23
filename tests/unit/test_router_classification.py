"""Unit tests for RouterEngine — LLM and per-domain engines mocked.

The router has three side effects we mock:
  1. configure_llamaindex(): would build a real OpenAI client.
  2. LedgerEngine / MemoryEngine / BrainEngine constructors: would open
     Postgres / Qdrant / Neo4j connections.
  3. The two LLM round-trips: classification, then synthesis.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.engines.config import EngineConfig
from src.engines.router import (
    _Classification,
    _RouterSubQuestion,
    _Synthesis,
    RouterEngine,
)
from src.schemas.query import (
    BrainQueryResult,
    LedgerQueryResult,
    MemoryQueryResult,
    SynthesizedResponse,
)


def _ledger_result() -> LedgerQueryResult:
    return LedgerQueryResult(
        sql_query_executed="SELECT count(*) FROM customers WHERE plan='enterprise'",
        summary="There are 42 enterprise customers.",
        row_count=1,
        data_points=[{"count": 42}],
    )


def _memory_result() -> MemoryQueryResult:
    return MemoryQueryResult(
        summary="PII retention is 90 days after account closure.",
        sources=["data-retention-policy.md"],
        confidence=0.82,
        relevant_facts=["PII: 90 days post-closure."],
    )


def _brain_result() -> BrainQueryResult:
    return BrainQueryResult(
        cypher_query_executed="MATCH (t:Team {name:'team-billing'})-[:OWNS]->(p) RETURN p.name",
        summary="team-billing owns 2 pipelines.",
        nodes_traversed=2,
        relationships_found=["team-billing OWNS etl_billing_daily"],
        dependency_chain=None,
    )


@pytest.fixture
def mock_router(monkeypatch) -> tuple[RouterEngine, MagicMock]:
    """Construct a RouterEngine with all I/O mocked.

    Returns the router and the shared fake LLM so individual tests can
    set `.astructured_predict.side_effect` to script the two LLM calls.
    """
    # 1) Replace the engine classes with MagicMock factories.
    ledger_mock = MagicMock()
    ledger_mock.query = AsyncMock(return_value=_ledger_result())
    memory_mock = MagicMock()
    memory_mock.query = AsyncMock(return_value=_memory_result())
    brain_mock = MagicMock()
    brain_mock.query = AsyncMock(return_value=_brain_result())

    monkeypatch.setattr("src.engines.router.LedgerEngine", lambda c: ledger_mock)
    monkeypatch.setattr("src.engines.router.MemoryEngine", lambda c: memory_mock)
    monkeypatch.setattr("src.engines.router.BrainEngine", lambda c: brain_mock)

    # 2) Replace configure_llamaindex so we never build a real OpenAI client.
    fake_llm = MagicMock()
    fake_llm.astructured_predict = AsyncMock()
    monkeypatch.setattr(
        "src.engines.router.configure_llamaindex",
        lambda c: (fake_llm, MagicMock()),
    )

    config = EngineConfig(openai_api_key="test-key")
    router = RouterEngine(config)
    return router, fake_llm


# ─────────────────────────────────────────────────────────────────────────────
# Single-engine routing
# ─────────────────────────────────────────────────────────────────────────────


async def test_customer_question_routes_to_ledger(mock_router) -> None:
    router, fake_llm = mock_router
    fake_llm.astructured_predict.side_effect = [
        _Classification(sub_questions=[_RouterSubQuestion(engine="ledger", question="count enterprise")]),
        _Synthesis(answer="42 enterprise customers.", recommendation=None),
    ]
    response, sources = await router.query("How many enterprise customers?")
    assert isinstance(response, SynthesizedResponse)
    assert [s.source for s in sources] == ["ledger"]
    assert "42" in response.answer


async def test_sla_question_routes_to_memory(mock_router) -> None:
    router, fake_llm = mock_router
    fake_llm.astructured_predict.side_effect = [
        _Classification(sub_questions=[_RouterSubQuestion(engine="memory", question="SLA for etl_billing_daily")]),
        _Synthesis(answer="45 min latency, 99.9% uptime.", recommendation=None),
    ]
    response, sources = await router.query("What's the SLA for etl_billing_daily?")
    assert [s.source for s in sources] == ["memory"]
    assert sources[0].confidence == pytest.approx(0.82)  # from memory_result


async def test_ownership_question_routes_to_brain(mock_router) -> None:
    router, fake_llm = mock_router
    fake_llm.astructured_predict.side_effect = [
        _Classification(sub_questions=[_RouterSubQuestion(engine="brain", question="owner of orders")]),
        _Synthesis(answer="team-billing owns the orders table.", recommendation=None),
    ]
    response, sources = await router.query("Who owns the orders table?")
    assert [s.source for s in sources] == ["brain"]


# ─────────────────────────────────────────────────────────────────────────────
# Multi-engine decomposition
# ─────────────────────────────────────────────────────────────────────────────


async def test_complex_question_decomposes(mock_router) -> None:
    router, fake_llm = mock_router
    fake_llm.astructured_predict.side_effect = [
        _Classification(
            sub_questions=[
                _RouterSubQuestion(engine="ledger", question="top customers by spend"),
                _RouterSubQuestion(engine="memory", question="retention policy"),
                _RouterSubQuestion(engine="brain", question="downstream of orders"),
            ]
        ),
        _Synthesis(answer="cross-domain answer", recommendation="alert oncall"),
    ]
    response, sources = await router.query("multi-domain question")
    assert {s.source for s in sources} == {"ledger", "memory", "brain"}
    assert len(response.sub_questions) == 3
    assert response.recommendation == "alert oncall"


# ─────────────────────────────────────────────────────────────────────────────
# Failure paths
# ─────────────────────────────────────────────────────────────────────────────


async def test_classification_failure_falls_back_to_memory(mock_router) -> None:
    """If structured prediction blows up, router routes the original
    question to Memory as a safe default."""
    router, fake_llm = mock_router

    # First call (classification) raises; second call (synthesis) returns normally.
    async def _flaky_predict(cls, *args, **kwargs):
        if cls is _Classification:
            raise RuntimeError("LLM offline")
        return _Synthesis(answer="memory-only answer", recommendation=None)

    fake_llm.astructured_predict.side_effect = _flaky_predict
    response, sources = await router.query("anything")
    assert [s.source for s in sources] == ["memory"]


async def test_engine_failure_does_not_kill_query(mock_router) -> None:
    """Per-engine failure becomes a 0-confidence SourceDetail, not a crash."""
    router, fake_llm = mock_router
    router.ledger.query.side_effect = RuntimeError("postgres is angry")  # type: ignore[attr-defined]

    fake_llm.astructured_predict.side_effect = [
        _Classification(sub_questions=[_RouterSubQuestion(engine="ledger", question="x")]),
        _Synthesis(answer="degraded", recommendation=None),
    ]
    response, sources = await router.query("any ledger thing")
    assert len(sources) == 1
    assert sources[0].confidence == 0.0
    assert "unavailable" in sources[0].result_summary.lower()


# ─────────────────────────────────────────────────────────────────────────────
# Forced routing
# ─────────────────────────────────────────────────────────────────────────────


async def test_sources_filter_bypasses_classification(mock_router) -> None:
    router, fake_llm = mock_router
    # Only synthesis should be called — classification skipped entirely.
    fake_llm.astructured_predict.side_effect = [
        _Synthesis(answer="forced answer", recommendation=None),
    ]
    response, sources = await router.query(
        "tell me about billing",
        sources=["ledger", "brain"],
    )
    assert {s.source for s in sources} == {"ledger", "brain"}
    # Classification skipped → sub_questions is empty (no decomposition occurred)
    assert response.sub_questions == []
    # Exactly one LLM call (synthesis only)
    assert fake_llm.astructured_predict.call_count == 1


async def test_sources_filter_validates_engine_names(mock_router) -> None:
    router, _ = mock_router
    with pytest.raises(ValueError):
        await router.query("x", sources=["bogus"])
