"""Router — classifies a question, fans out to per-domain engines, synthesizes one answer.

Flow:
  question
    → (LLM, structured) _Classification { sub_questions: [{engine, question}, ...] }
    → asyncio.gather over LedgerEngine / MemoryEngine / BrainEngine
    → (LLM, structured) _Synthesis { answer, recommendation? }
    → SynthesizedResponse + list[SourceDetail]

`sources=[...]` short-circuits the classification step and routes the
original question directly to each named engine.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Literal, Optional

from llama_index.core.prompts import PromptTemplate
from pydantic import BaseModel, Field

from src.engines.brain import BrainEngine
from src.engines.config import EngineConfig, configure_llamaindex
from src.engines.ledger import LedgerEngine
from src.engines.memory import MemoryEngine
from src.schemas.api import SourceDetail
from src.schemas.query import (
    BrainQueryResult,
    LedgerQueryResult,
    MemoryQueryResult,
    SynthesizedResponse,
)

log = logging.getLogger(__name__)

# Static confidences for engines whose retrieval step is deterministic.
# Memory uses its own per-call retrieval confidence instead.
_LEDGER_CONFIDENCE: float = 0.9
_BRAIN_CONFIDENCE: float = 0.85

EngineName = Literal["ledger", "memory", "brain"]
_ALL_ENGINES: tuple[EngineName, ...] = ("ledger", "memory", "brain")


# ─────────────────────────────────────────────────────────────────────────────
# Structured-output models — LLM-side only, distinct from the API schemas
# ─────────────────────────────────────────────────────────────────────────────


class _RouterSubQuestion(BaseModel):
    engine: EngineName = Field(description="Which engine should answer this sub-question")
    question: str = Field(description="The self-contained, engine-specific sub-question")


class _Classification(BaseModel):
    sub_questions: list[_RouterSubQuestion] = Field(
        description="1–3 sub-questions, one per engine that needs to be consulted",
    )


class _Synthesis(BaseModel):
    answer: str = Field(description="The final synthesized answer for the user")
    recommendation: Optional[str] = Field(
        default=None,
        description="An actionable next step if the answer suggests one; null otherwise",
    )


# ─────────────────────────────────────────────────────────────────────────────
# Prompts
# ─────────────────────────────────────────────────────────────────────────────

CLASSIFICATION_PROMPT = PromptTemplate(
    """You are a query router for a DataOps Knowledge Hub with 3 data stores:

1. LEDGER (PostgreSQL) — Contains: customers, orders, products tables.
   Use for: numerical questions, counts, aggregations, revenue, top-N,
   filtering by status/plan/date.
   Examples: "How many enterprise customers?", "Total revenue this month?",
             "Top 5 customers by spend"

2. MEMORY (Qdrant Vector Store) — Contains: data retention policies, SLA
   definitions, incident runbooks, data dictionaries, pipeline event logs,
   user activity logs.
   Use for: policy questions, procedure questions, "what happened"
   questions, historical events, definitions.
   Examples: "What is the retention policy for PII?",
             "What's the SLA for etl_billing_daily?",
             "What happened in the last failure?"

3. BRAIN (Neo4j Graph) — Contains: pipelines, tables, dashboards, teams,
   and their relationships (OWNS, READS_FROM, WRITES_TO, FEEDS, USED_BY).
   Use for: relationship questions, dependency/lineage questions, ownership,
   impact analysis, "what connects to what".
   Examples: "Who owns the billing pipeline?",
             "What's impacted if orders table goes down?",
             "Show lineage of fact_revenue"

Rules:
- Simple single-domain questions: return 1 sub-question.
- Cross-domain questions: decompose into 2–3 sub-questions, one per
  relevant engine. Never more than 3.
- Each sub-question must be self-contained and rephrased for the target
  engine's vocabulary (e.g. don't ask the Ledger about "lineage").

Question: {question}
"""
)


SYNTHESIS_PROMPT = PromptTemplate(
    """Synthesize a comprehensive answer to the user's question from the
sub-question results below.

Original question: {question}

Sub-question results:
{formatted_results}

Write a clear, actionable answer that integrates insights from every
source that returned useful data. If a source reported an error or was
unavailable, ignore it. If the answer naturally suggests a next step,
include it as a `recommendation`; otherwise leave it null.
"""
)


def _format_results_for_synthesis(results: list[tuple[EngineName, Any]]) -> str:
    """Render per-engine results as a compact block for the synthesis prompt."""
    blocks: list[str] = []
    for engine, result in results:
        if isinstance(result, LedgerQueryResult):
            blocks.append(
                f"[LEDGER]\n  SQL: {result.sql_query_executed}\n  Summary: {result.summary}\n"
                f"  Rows returned: {result.row_count}"
            )
        elif isinstance(result, MemoryQueryResult):
            blocks.append(
                f"[MEMORY]\n  Sources: {', '.join(result.sources) or '(none)'}\n"
                f"  Summary: {result.summary}\n  Retrieval confidence: {result.confidence:.2f}"
            )
        elif isinstance(result, BrainQueryResult):
            blocks.append(
                f"[BRAIN]\n  Cypher: {result.cypher_query_executed}\n"
                f"  Summary: {result.summary}\n  Nodes traversed: {result.nodes_traversed}"
            )
        else:
            blocks.append(f"[{engine.upper()}] (unavailable: {result})")
    return "\n\n".join(blocks)


# ─────────────────────────────────────────────────────────────────────────────
# Router
# ─────────────────────────────────────────────────────────────────────────────


class RouterEngine:
    """Composes Ledger + Memory + Brain through LLM-driven classification."""

    def __init__(self, config: EngineConfig) -> None:
        self.config = config
        llm, _ = configure_llamaindex(config)
        self._llm = llm
        self.ledger = LedgerEngine(config)
        self.memory = MemoryEngine(config)
        self.brain = BrainEngine(config)

    def close(self) -> None:
        """Release per-engine resources (Neo4j driver, etc.)."""
        try:
            self.brain.close()
        except Exception:  # noqa: BLE001 — best effort on teardown
            pass

    # ── Public entrypoint ────────────────────────────────────────────────

    async def query(
        self,
        question: str,
        sources: list[str] | None = None,
    ) -> tuple[SynthesizedResponse, list[SourceDetail]]:
        # 1. Classify (or short-circuit on forced sources)
        if sources:
            chosen = [s for s in sources if s in _ALL_ENGINES]
            if not chosen:
                raise ValueError(f"`sources` must be a subset of {_ALL_ENGINES}; got {sources!r}")
            sub_qs: list[_RouterSubQuestion] = [
                _RouterSubQuestion(engine=s, question=question) for s in chosen  # type: ignore[arg-type]
            ]
            sub_question_strs: list[str] = []  # no decomposition happened
        else:
            classification = await self._classify(question)
            sub_qs = classification.sub_questions or [
                _RouterSubQuestion(engine="memory", question=question)
            ]
            sub_question_strs = [sq.question for sq in sub_qs]

        # 2. Fan out in parallel, surviving per-engine failures
        results = await self._execute(sub_qs)

        # 3. Synthesize (only if at least one engine returned a real result)
        successful = [(eng, res) for eng, res in results if not isinstance(res, Exception)]
        if successful:
            try:
                synthesis = await self._llm.astructured_predict(
                    _Synthesis,
                    SYNTHESIS_PROMPT,
                    question=question,
                    formatted_results=_format_results_for_synthesis(successful),
                )
                answer = synthesis.answer
                recommendation = synthesis.recommendation
            except Exception as exc:  # noqa: BLE001 — degrade gracefully
                log.warning("router synthesis failed: %s", exc)
                answer = "Sub-questions executed but synthesis failed; see sources_consulted for raw results."
                recommendation = None
        else:
            answer = "All engines failed to answer this question."
            recommendation = None

        # 4. Build SourceDetail per engine consulted
        source_details: list[SourceDetail] = [
            self._build_source_detail(eng, res) for eng, res in results
        ]

        # 5. Aggregate confidence — mean of per-engine confidences
        confidences = [sd.confidence for sd in source_details]
        overall_confidence = sum(confidences) / len(confidences) if confidences else 0.0

        synthesized = SynthesizedResponse(
            answer=answer,
            sub_questions=sub_question_strs,
            sources_consulted=[sd.source for sd in source_details],
            confidence=max(0.0, min(1.0, overall_confidence)),
            recommendation=recommendation,
        )
        return synthesized, source_details

    # ── Internals ────────────────────────────────────────────────────────

    async def _classify(self, question: str) -> _Classification:
        try:
            return await self._llm.astructured_predict(
                _Classification,
                CLASSIFICATION_PROMPT,
                question=question,
            )
        except Exception as exc:  # noqa: BLE001 — fall back to a Memory-only route
            log.warning("classification failed (%s) — defaulting to MEMORY-only route", exc)
            return _Classification(
                sub_questions=[_RouterSubQuestion(engine="memory", question=question)]
            )

    async def _execute(
        self,
        sub_qs: list[_RouterSubQuestion],
    ) -> list[tuple[EngineName, Any]]:
        tasks = [self._run_engine(sq.engine, sq.question) for sq in sub_qs]
        # `return_exceptions=True` — any single engine failure becomes an
        # exception value in the result list, not a cancellation.
        raw = await asyncio.gather(*tasks, return_exceptions=True)
        return [(sq.engine, r) for sq, r in zip(sub_qs, raw, strict=True)]

    async def _run_engine(self, engine_name: EngineName, question: str) -> Any:
        if engine_name == "ledger":
            return await self.ledger.query(question)
        if engine_name == "memory":
            return await self.memory.query(question)
        if engine_name == "brain":
            return await self.brain.query(question)
        raise ValueError(f"unknown engine: {engine_name!r}")

    def _build_source_detail(self, engine_name: EngineName, result: Any) -> SourceDetail:
        if isinstance(result, Exception):
            return SourceDetail(
                source=engine_name,
                data_store=_data_store_for(engine_name),
                query_used="",
                result_summary=f"Source unavailable: {result}",
                confidence=0.0,
            )
        if isinstance(result, LedgerQueryResult):
            return SourceDetail(
                source="ledger",
                data_store="postgresql",
                query_used=result.sql_query_executed,
                result_summary=result.summary,
                confidence=_LEDGER_CONFIDENCE,
            )
        if isinstance(result, MemoryQueryResult):
            return SourceDetail(
                source="memory",
                data_store="qdrant",
                query_used=f"Vector search (top_k={self.config.memory_top_k})",
                result_summary=result.summary,
                confidence=result.confidence,
            )
        if isinstance(result, BrainQueryResult):
            return SourceDetail(
                source="brain",
                data_store="neo4j",
                query_used=result.cypher_query_executed,
                result_summary=result.summary,
                confidence=_BRAIN_CONFIDENCE,
            )
        # Should be unreachable.
        return SourceDetail(
            source=engine_name,
            data_store=_data_store_for(engine_name),
            query_used="",
            result_summary=f"Unexpected result type: {type(result).__name__}",
            confidence=0.0,
        )


def _data_store_for(engine_name: EngineName) -> str:
    return {"ledger": "postgresql", "memory": "qdrant", "brain": "neo4j"}[engine_name]
