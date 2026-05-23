"""Query-engine output contracts.

Each per-domain engine returns one of the *Result models below; the
router/sub-question engine returns a SynthesizedResponse. Every field's
`description` is read by LlamaIndex and shipped to the LLM as part of
the structured-output prompt — better descriptions ⇒ better extractions.
"""

from typing import Optional

from pydantic import BaseModel, Field

from src.schemas.domain import DependencyChain


class LedgerQueryResult(BaseModel):
    """Structured result from a Ledger (Text-to-SQL) query."""

    sql_query_executed: str = Field(description="The SQL query that was generated and executed")
    summary: str = Field(description="Natural language summary of the SQL result")
    row_count: int = Field(description="Number of rows returned")
    data_points: list[dict] = Field(
        default_factory=list,
        description="Key data points extracted from the result set",
    )


class MemoryQueryResult(BaseModel):
    """Structured result from a Memory (Vector Search) query."""

    summary: str = Field(description="Synthesized answer from retrieved documents")
    sources: list[str] = Field(
        default_factory=list,
        description="Source document names/paths used to build the summary",
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Retrieval confidence in [0, 1] — typically derived from top similarity scores",
    )
    relevant_facts: list[str] = Field(
        default_factory=list,
        description="Key facts extracted from the retrieved chunks",
    )


class BrainQueryResult(BaseModel):
    """Structured result from a Brain (Graph Traversal) query."""

    cypher_query_executed: str = Field(description="The Cypher query that was generated and executed")
    summary: str = Field(description="Natural language summary of the graph result")
    nodes_traversed: int = Field(description="Number of nodes visited during traversal")
    relationships_found: list[str] = Field(
        default_factory=list,
        description="Key relationships discovered (e.g. 'Pipeline A FEEDS Pipeline B')",
    )
    dependency_chain: Optional[DependencyChain] = Field(
        default=None,
        description="Optional impact-analysis chain when the query asked about downstream effects",
    )


class SynthesizedResponse(BaseModel):
    """Final synthesized response combining results from multiple engines."""

    answer: str = Field(description="Complete synthesized answer to the user's question")
    sub_questions: list[str] = Field(
        default_factory=list,
        description="Sub-questions the router decomposed the original question into",
    )
    sources_consulted: list[str] = Field(
        description="Which engines were consulted: any subset of {'ledger', 'memory', 'brain'}",
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Overall confidence in the synthesized answer, [0, 1]",
    )
    recommendation: Optional[str] = Field(
        default=None,
        description="Actionable recommendation derived from the answer, if applicable",
    )


__all__ = [
    "LedgerQueryResult",
    "MemoryQueryResult",
    "BrainQueryResult",
    "SynthesizedResponse",
]
