"""Entrypoint for the ingestion pipeline.

Run via: `make ingest` (which calls `python -m src.ingestion.run`).
"""

from __future__ import annotations

import asyncio
import logging
import time

from src.ingestion.config import IngestionConfig
from src.ingestion.pipeline import build_pipeline, run_pipeline
from src.ingestion.readers import (
    MongoDBReader,
    SeaweedFSReader,
    bootstrap_seed_docs,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
log = logging.getLogger("ingestion")


async def main() -> int:
    config = IngestionConfig()
    log.info(
        "starting ingest — qdrant=%s:%d collection=%s",
        config.qdrant_host,
        config.qdrant_port,
        config.qdrant_collection,
    )

    uploaded = bootstrap_seed_docs(config)
    if uploaded:
        log.info("bootstrapped %d seed docs into s3://%s/governance/", uploaded, config.seaweedfs_bucket)

    log.info("loading documents from SeaweedFS...")
    seaweedfs_docs = SeaweedFSReader(config).load_data()
    log.info("  → %d documents from SeaweedFS", len(seaweedfs_docs))

    log.info("loading documents from MongoDB...")
    mongo_docs = MongoDBReader(config).load_data()
    log.info("  → %d documents from MongoDB", len(mongo_docs))

    all_documents = seaweedfs_docs + mongo_docs
    if not all_documents:
        log.warning("no documents to ingest — exiting")
        return 0
    log.info("total documents to ingest: %d", len(all_documents))

    pipeline = build_pipeline(config)
    t0 = time.perf_counter()
    nodes = await run_pipeline(pipeline, all_documents, config=config)
    elapsed = time.perf_counter() - t0
    log.info(
        "ingestion complete — %d nodes indexed in Qdrant in %.1fs",
        len(nodes),
        elapsed,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
