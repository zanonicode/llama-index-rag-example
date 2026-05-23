"""LlamaIndex IngestionPipeline — semantic chunking + LLM-driven metadata + Qdrant index."""

from __future__ import annotations

import logging
from typing import Iterable

from llama_index.core import Settings
from llama_index.core.extractors import (
    KeywordExtractor,
    QuestionsAnsweredExtractor,
    SummaryExtractor,
    TitleExtractor,
)
from llama_index.core.ingestion import IngestionPipeline
from llama_index.core.node_parser import (
    SemanticSplitterNodeParser,
    SentenceSplitter,
)
from llama_index.core.schema import Document
from llama_index.embeddings.openai import OpenAIEmbedding
from llama_index.llms.openai import OpenAI
from llama_index.vector_stores.qdrant import QdrantVectorStore
from qdrant_client import AsyncQdrantClient, QdrantClient

from src.ingestion.config import IngestionConfig

log = logging.getLogger(__name__)


def configure_llamaindex_globals(config: IngestionConfig) -> tuple[OpenAI, OpenAIEmbedding]:
    """Set LlamaIndex's process-wide LLM + embed model.

    The Title/Summary/Keyword/QuestionsAnswered extractors lazily look up
    `Settings.llm` at call-time; if it's unset, they fail with a generic
    `LLM not configured` error.
    """
    llm = OpenAI(model=config.llm_model, api_key=config.openai_api_key)
    embed = OpenAIEmbedding(model=config.embedding_model, api_key=config.openai_api_key)
    Settings.llm = llm
    Settings.embed_model = embed
    return llm, embed


def _build_vector_store(config: IngestionConfig) -> QdrantVectorStore:
    # Both clients are required: pipeline.arun() calls vector_store.async_add()
    # which needs aclient; sync code paths use client.
    client = QdrantClient(host=config.qdrant_host, port=config.qdrant_port)
    aclient = AsyncQdrantClient(host=config.qdrant_host, port=config.qdrant_port)
    return QdrantVectorStore(
        client=client,
        aclient=aclient,
        collection_name=config.qdrant_collection,
    )


def build_pipeline(
    config: IngestionConfig,
    *,
    use_semantic_splitter: bool = True,
) -> IngestionPipeline:
    """Construct an IngestionPipeline. Defaults to semantic chunking; pass
    `use_semantic_splitter=False` to use the fixed-size sentence splitter
    (used as a fallback if semantic chunking errors out on a batch)."""
    llm, embed = configure_llamaindex_globals(config)
    vector_store = _build_vector_store(config)

    if use_semantic_splitter:
        splitter = SemanticSplitterNodeParser(
            buffer_size=1,
            breakpoint_percentile_threshold=95,
            embed_model=embed,
        )
    else:
        splitter = SentenceSplitter(
            chunk_size=config.chunk_size,
            chunk_overlap=config.chunk_overlap,
        )

    transformations: list = [
        splitter,
        TitleExtractor(nodes=3, llm=llm),
        SummaryExtractor(summaries=["self"], llm=llm),
        KeywordExtractor(keywords=5, llm=llm),
        QuestionsAnsweredExtractor(questions=3, llm=llm),
        embed,
    ]

    return IngestionPipeline(
        transformations=transformations,
        vector_store=vector_store,
    )


async def run_pipeline(
    pipeline: IngestionPipeline,
    documents: Iterable[Document],
    *,
    config: IngestionConfig | None = None,
) -> list:
    """Run the pipeline; on any failure, retry once with the sentence splitter.

    The semantic splitter relies on an LLM-embedded similarity walk, which
    can fail on edge-case content (zero-length docs, unusual encodings).
    Falling back batch-wise to a deterministic splitter keeps ingestion
    finishing even on imperfect inputs.
    """
    docs = list(documents)
    try:
        return await pipeline.arun(documents=docs, show_progress=True)
    except Exception as exc:  # noqa: BLE001 — intentional broad catch for fallback
        if config is None:
            raise
        log.warning("semantic pipeline failed (%s) — retrying with SentenceSplitter", exc)
        fallback = build_pipeline(config, use_semantic_splitter=False)
        return await fallback.arun(documents=docs, show_progress=True)
