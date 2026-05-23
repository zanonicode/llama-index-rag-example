"""Readers that pull data from SeaweedFS and MongoDB into LlamaIndex `Document` objects.

The Memory layer (Qdrant) is for unstructured + semi-structured content only:
- SeaweedFS holds governance docs, runbooks, SLA definitions, generated reports
- MongoDB holds pipeline event logs and user activity logs
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import boto3
from botocore.client import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError
from llama_index.core.schema import Document
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from src.ingestion.config import IngestionConfig

log = logging.getLogger(__name__)

# File extensions we can decode as text. Anything else (PDFs, binary blobs)
# is skipped with a warning — adding `pypdf` would be a one-line change later.
TEXT_EXTENSIONS = {".md", ".markdown", ".txt", ".csv", ".json", ".log"}


# ─────────────────────────────────────────────────────────────────────────────
# SeaweedFS reader
# ─────────────────────────────────────────────────────────────────────────────


def _open_s3(config: IngestionConfig):
    return boto3.client(
        "s3",
        endpoint_url=f"http://{config.seaweedfs_host}:{config.seaweedfs_port}",
        aws_access_key_id=config.aws_access_key_id,
        aws_secret_access_key=config.aws_secret_access_key,
        region_name=config.aws_default_region,
        config=BotoConfig(signature_version="s3v4", retries={"max_attempts": 3}),
    )


def bootstrap_seed_docs(
    config: IngestionConfig,
    local_dir: Path = Path("infra/docs"),
    prefix: str = "governance/",
) -> int:
    """One-time bootstrap: upload local seed docs to SeaweedFS.

    Idempotent — skipped entirely if any object already exists under `prefix`.
    Returns the number of files uploaded.
    """
    if not local_dir.is_dir():
        log.warning("seed-doc dir not found: %s", local_dir)
        return 0

    s3 = _open_s3(config)
    try:
        existing = s3.list_objects_v2(Bucket=config.seaweedfs_bucket, Prefix=prefix, MaxKeys=1)
        if existing.get("KeyCount", 0) > 0:
            log.info("seaweedfs already has objects under %s — skipping bootstrap", prefix)
            return 0
    except (BotoCoreError, ClientError) as exc:
        log.warning("could not list seaweedfs (will try to upload anyway): %s", exc)

    count = 0
    for f in sorted(local_dir.iterdir()):
        if not f.is_file():
            continue
        key = f"{prefix}{f.name}"
        s3.upload_file(str(f), config.seaweedfs_bucket, key)
        log.info("uploaded s3://%s/%s", config.seaweedfs_bucket, key)
        count += 1
    return count


class SeaweedFSReader:
    """Reads every object from the SeaweedFS bucket and yields LlamaIndex Documents.

    Binary formats (PDFs etc.) are skipped with a warning.
    """

    def __init__(self, config: IngestionConfig) -> None:
        self.config = config
        self.client = _open_s3(config)

    def load_data(self) -> list[Document]:
        bucket = self.config.seaweedfs_bucket
        try:
            paginator = self.client.get_paginator("list_objects_v2")
            keys: list[str] = []
            for page in paginator.paginate(Bucket=bucket):
                for obj in page.get("Contents", []) or []:
                    keys.append(obj["Key"])
        except (BotoCoreError, ClientError) as exc:
            log.warning("seaweedfs list failed: %s", exc)
            return []

        docs: list[Document] = []
        for key in keys:
            suffix = Path(key).suffix.lower()
            if suffix not in TEXT_EXTENSIONS:
                log.warning("skipping %s — unsupported extension %s (add pypdf to handle PDFs)", key, suffix)
                continue
            try:
                obj = self.client.get_object(Bucket=bucket, Key=key)
                body = obj["Body"].read().decode("utf-8", errors="replace")
                last_modified: datetime | None = obj.get("LastModified")
                docs.append(
                    Document(
                        text=body,
                        metadata={
                            "source_type": "seaweedfs",
                            "bucket": bucket,
                            "file_name": Path(key).name,
                            "file_path": key,
                            "file_type": suffix.lstrip("."),
                            "upload_date": last_modified.isoformat() if last_modified else None,
                        },
                    )
                )
            except (BotoCoreError, ClientError) as exc:
                log.warning("seaweedfs get_object failed for %s: %s", key, exc)
                continue

        log.info("seaweedfs: loaded %d documents from %d keys", len(docs), len(keys))
        return docs


# ─────────────────────────────────────────────────────────────────────────────
# MongoDB reader
# ─────────────────────────────────────────────────────────────────────────────


def _format_event_log(d: dict[str, Any]) -> str:
    """Render a Mongo event_log row as a search-friendly text blob."""
    parts = [
        f"Pipeline: {d.get('pipeline_name', '?')}",
        f"Status: {d.get('status', '?')}",
        f"Severity: {d.get('severity', '?')}",
        f"Duration: {d.get('duration_seconds', 0)}s",
        f"Records processed: {d.get('records_processed', 0)}",
    ]
    if err := d.get("error_message"):
        parts.append(f"Error: {err}")
    if ts := d.get("timestamp"):
        parts.append(f"Timestamp: {ts.isoformat() if hasattr(ts, 'isoformat') else ts}")
    return "\n".join(parts)


def _format_activity(d: dict[str, Any]) -> str:
    parts = [
        f"User: {d.get('user_id', '?')}",
        f"Action: {d.get('action', '?')}",
        f"Session: {d.get('session_id', '?')}",
    ]
    meta = d.get("metadata") or {}
    for k, v in meta.items():
        parts.append(f"{k}: {v}")
    if ts := d.get("timestamp"):
        parts.append(f"Timestamp: {ts.isoformat() if hasattr(ts, 'isoformat') else ts}")
    return "\n".join(parts)


class MongoDBReader:
    """Reads the most-recent event_logs and user_activity into Documents."""

    def __init__(self, config: IngestionConfig) -> None:
        self.config = config

    def _connect(self) -> MongoClient:
        return MongoClient(
            host=self.config.mongo_host,
            port=self.config.mongo_port,
            serverSelectionTimeoutMS=5000,
        )

    def load_data(self) -> list[Document]:
        cutoff = datetime.now(UTC) - timedelta(hours=self.config.mongo_lookback_hours)
        try:
            client = self._connect()
        except PyMongoError as exc:
            log.warning("mongo connect failed: %s", exc)
            return []

        try:
            db = client[self.config.mongo_db]
            docs: list[Document] = []

            # event_logs
            try:
                events = list(
                    db["event_logs"]
                    .find({"timestamp": {"$gte": cutoff}})
                    .sort("timestamp", -1)
                    .limit(self.config.mongo_event_limit)
                )
            except PyMongoError as exc:
                log.warning("mongo event_logs read failed: %s", exc)
                events = []

            for e in events:
                docs.append(
                    Document(
                        text=_format_event_log(e),
                        metadata={
                            "source_type": "mongodb",
                            "collection": "event_logs",
                            "pipeline_name": e.get("pipeline_name"),
                            "status": e.get("status"),
                            "severity": e.get("severity"),
                        },
                    )
                )

            # user_activity
            try:
                activities = list(
                    db["user_activity"]
                    .find({"timestamp": {"$gte": cutoff}})
                    .sort("timestamp", -1)
                    .limit(self.config.mongo_activity_limit)
                )
            except PyMongoError as exc:
                log.warning("mongo user_activity read failed: %s", exc)
                activities = []

            for a in activities:
                docs.append(
                    Document(
                        text=_format_activity(a),
                        metadata={
                            "source_type": "mongodb",
                            "collection": "user_activity",
                            "action": a.get("action"),
                            "user_id": a.get("user_id"),
                        },
                    )
                )

            log.info(
                "mongodb: loaded %d documents (%d event_logs, %d user_activity)",
                len(docs),
                len(events),
                len(activities),
            )
            return docs
        finally:
            client.close()
