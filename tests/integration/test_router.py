"""Integration tests for the full RouterEngine — real LLM + real stores."""

from __future__ import annotations

import pytest

from src.engines.router import RouterEngine
from src.schemas.api import SourceDetail
from src.schemas.query import SynthesizedResponse


@pytest.fixture
def router(config):
    r = RouterEngine(config)
    yield r
    r.close()


@pytest.mark.integration
class TestRouterEngine:
    async def test_single_engine_routing(self, router) -> None:
        response, sources = await router.query("How many enterprise customers?")
        assert isinstance(response, SynthesizedResponse)
        assert len(sources) == 1
        assert sources[0].source == "ledger"
        assert isinstance(sources[0], SourceDetail)

    async def test_multi_engine_routing(self, router) -> None:
        response, sources = await router.query(
            "What are the top customers by revenue, what's the SLA for billing, "
            "and what depends on the orders table?"
        )
        assert isinstance(response, SynthesizedResponse)
        assert len(sources) >= 2
        assert len(response.sub_questions) >= 2

    async def test_forced_routing(self, router) -> None:
        response, sources = await router.query(
            "Tell me everything about billing",
            sources=["ledger", "brain"],
        )
        assert isinstance(response, SynthesizedResponse)
        assert all(s.source in {"ledger", "brain"} for s in sources)
        # Forced routing skips decomposition entirely.
        assert response.sub_questions == []
