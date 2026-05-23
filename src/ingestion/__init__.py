"""Ingestion layer — pulls from SeaweedFS + MongoDB, indexes into Qdrant (Memory).

Entrypoint: `python -m src.ingestion.run` (or `make ingest`).
"""

from src.ingestion.config import IngestionConfig
from src.ingestion.pipeline import build_pipeline, configure_llamaindex_globals, run_pipeline
from src.ingestion.readers import MongoDBReader, SeaweedFSReader, bootstrap_seed_docs

__all__ = [
    "IngestionConfig",
    "SeaweedFSReader",
    "MongoDBReader",
    "bootstrap_seed_docs",
    "build_pipeline",
    "configure_llamaindex_globals",
    "run_pipeline",
]
