"""Memory engine — vector similarity search over Qdrant."""

from __future__ import annotations

import asyncio
import logging

from llama_index.core import VectorStoreIndex
from llama_index.vector_stores.qdrant import QdrantVectorStore
from qdrant_client import AsyncQdrantClient, QdrantClient

from src.engines.config import EngineConfig, configure_llamaindex
from src.schemas.query import MemoryQueryResult

log = logging.getLogger(__name__)

_FACT_PREVIEW_CHARS = 240


def _clamp_unit(x: float) -> float:
    if x < 0.0:
        return 0.0
    if x > 1.0:
        return 1.0
    return x


class MemoryEngine:
    """Vector retrieval + tree-summarize synthesis over the dataops-memory collection."""

    def __init__(self, config: EngineConfig) -> None:
        self.config = config
        llm, embed = configure_llamaindex(config)
        self._llm = llm
        # Both sync + async qdrant clients — the engine's async query path
        # routes through async_*, the sync path through *_.
        self._client = QdrantClient(host=config.qdrant_host, port=config.qdrant_port)
        self._aclient = AsyncQdrantClient(host=config.qdrant_host, port=config.qdrant_port)
        self._vector_store = QdrantVectorStore(
            client=self._client,
            aclient=self._aclient,
            collection_name=config.qdrant_collection,
        )
        # Build the index from the existing collection — no re-ingestion.
        self._index = VectorStoreIndex.from_vector_store(
            vector_store=self._vector_store,
            embed_model=embed,
        )
        self._engine = self._index.as_query_engine(
            similarity_top_k=config.memory_top_k,
            response_mode="tree_summarize",
            llm=llm,
        )

    async def query(self, question: str) -> MemoryQueryResult:
        try:
            response = await asyncio.wait_for(
                self._engine.aquery(question),
                timeout=self.config.query_timeout_seconds,
            )
        except asyncio.TimeoutError:
            log.warning("memory query timed out: %s", question)
            return MemoryQueryResult(
                summary=f"Query timed out after {self.config.query_timeout_seconds}s.",
                sources=[],
                confidence=0.0,
                relevant_facts=[],
            )

        source_nodes = getattr(response, "source_nodes", []) or []

        sources: list[str] = []
        scores: list[float] = []
        facts: list[str] = []
        seen: set[str] = set()

        for n in source_nodes:
            meta = getattr(n.node, "metadata", {}) or {}
            # Prefer the human-readable file name; fall back to source_type.
            label = (
                meta.get("file_name")
                or meta.get("collection")
                or meta.get("source_type")
                or "unknown"
            )
            if label not in seen:
                sources.append(label)
                seen.add(label)

            if n.score is not None:
                scores.append(_clamp_unit(float(n.score)))

            text = (getattr(n.node, "text", "") or "").strip().replace("\n", " ")
            if text:
                facts.append(text[:_FACT_PREVIEW_CHARS])

        confidence = sum(scores) / len(scores) if scores else 0.0

        return MemoryQueryResult(
            summary=str(response).strip() or "(no synthesized answer)",
            sources=sources,
            confidence=_clamp_unit(confidence),
            relevant_facts=facts,
        )
