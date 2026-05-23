"""DataOps Knowledge Hub — Continuous Data Generator.

Runs as a sidecar container alongside the infra stack. Every
GENERATOR_INTERVAL_SECONDS seconds it produces a correlated batch
of writes across Postgres (Ledger), MongoDB (Events) and
SeaweedFS (Data Lake), simulating a live enterprise operation.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import random
import signal
import string
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Callable, TypeVar

import boto3
import psycopg2
import psycopg2.extras
from botocore.client import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError
from faker import Faker
from pymongo import MongoClient
from pymongo.errors import PyMongoError

# ─────────────────────────────────────────────────────────────────────────────
# Config
# ─────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Settings:
    """Generator runtime configuration loaded from environment."""

    interval_seconds: int

    pg_host: str
    pg_port: int
    pg_db: str
    pg_user: str
    pg_password: str

    mongo_host: str
    mongo_port: int
    mongo_db: str

    s3_endpoint: str
    s3_bucket: str
    aws_access_key_id: str
    aws_secret_access_key: str
    aws_region: str

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            interval_seconds=int(os.getenv("GENERATOR_INTERVAL_SECONDS", "30")),
            pg_host=os.getenv("POSTGRES_HOST", "postgres"),
            pg_port=int(os.getenv("POSTGRES_PORT", "5432")),
            pg_db=os.getenv("POSTGRES_DB", "dataops"),
            pg_user=os.getenv("POSTGRES_USER", "dataops"),
            pg_password=os.getenv("POSTGRES_PASSWORD", "dataops123"),
            mongo_host=os.getenv("MONGO_HOST", "mongo"),
            mongo_port=int(os.getenv("MONGO_PORT", "27017")),
            mongo_db=os.getenv("MONGO_DB", "dataops"),
            s3_endpoint=f"http://{os.getenv('SEAWEEDFS_HOST', 'seaweedfs')}:{os.getenv('SEAWEEDFS_PORT', '8333')}",
            s3_bucket=os.getenv("SEAWEEDFS_BUCKET", "dataops-lake"),
            aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID", "any"),
            aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY", "any"),
            aws_region=os.getenv("AWS_DEFAULT_REGION", "us-east-1"),
        )


# ─────────────────────────────────────────────────────────────────────────────
# Logging — JSON lines, no extra deps
# ─────────────────────────────────────────────────────────────────────────────


class JsonFormatter(logging.Formatter):
    """Minimal JSON-lines formatter so logs are grep-able and DB-loadable."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "msg": record.getMessage(),
        }
        # Promote anything attached via `extra=...` to top-level fields.
        for key, value in record.__dict__.items():
            if key in {"args", "msg", "levelname", "name", "exc_info", "exc_text",
                       "stack_info", "lineno", "funcName", "created", "msecs",
                       "relativeCreated", "thread", "threadName", "processName",
                       "process", "filename", "module", "pathname", "levelno",
                       "message", "taskName"}:
                continue
            payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def setup_logging() -> logging.Logger:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    return logging.getLogger("generator")


log = setup_logging()


# ─────────────────────────────────────────────────────────────────────────────
# Retry helper — sync function, called from asyncio via to_thread
# ─────────────────────────────────────────────────────────────────────────────

T = TypeVar("T")


async def aretry(
    fn: Callable[..., T],
    *args: Any,
    attempts: int = 3,
    base: float = 1.0,
    label: str = "",
) -> T:
    """Run a blocking function with exponential backoff in the default executor."""
    last_exc: Exception | None = None
    for i in range(attempts):
        try:
            return await asyncio.to_thread(fn, *args)
        except Exception as exc:  # noqa: BLE001 — log + decide to retry
            last_exc = exc
            if i == attempts - 1:
                break
            delay = base * (2**i)
            log.warning(
                "retryable error, backing off",
                extra={"op": label, "attempt": i + 1, "delay_s": delay, "err": str(exc)},
            )
            await asyncio.sleep(delay)
    assert last_exc is not None
    raise last_exc


# ─────────────────────────────────────────────────────────────────────────────
# Faker — pt_BR for realistic Brazilian customer data
# ─────────────────────────────────────────────────────────────────────────────


fake = Faker("pt_BR")
Faker.seed()  # OS-randomized — each container run differs

PLANS = ["free"] * 6 + ["pro"] * 3 + ["enterprise"]  # 60/30/10
ORDER_STATUSES = (
    ["completed"] * 70 + ["pending"] * 15 + ["failed"] * 10 + ["refunded"] * 5
)
PIPELINES = [
    "etl_billing_daily",
    "etl_orders_hourly",
    "etl_customer_sync",
    "analytics_revenue_agg",
]
EVENT_STATUSES = ["completed"] * 85 + ["failed"] * 10 + ["warning"] * 5
ERROR_MESSAGES = [
    "Connection timeout to source DB",
    "Schema mismatch on column revenue",
    "Out of memory during aggregation",
    "Source file missing in S3",
    "Lock wait timeout exceeded",
    "Foreign key violation on dim_customers",
]
USER_ACTIONS = [
    "query_executed",
    "dashboard_viewed",
    "export_requested",
    "schema_browsed",
    "pipeline_triggered",
]
PRODUCT_CATEGORIES = ["Analytics", "Integration", "Storage", "Compute"]
PRODUCT_NAME_PREFIXES = [
    "Stream", "Insight", "Vault", "Forge", "Pulse", "Atlas", "Beacon", "Cipher",
    "Quanta", "Helix", "Mosaic", "Spark", "Edge", "Lens", "Orbit",
]
PRODUCT_NAME_SUFFIXES = [
    "ETL", "Lake", "Warehouse", "Stream", "Engine", "Cluster",
    "Pipeline", "Sync", "Mesh", "Hub", "Gateway",
]


def random_id(prefix: str, n: int = 8) -> str:
    return f"{prefix}_{''.join(random.choices(string.hexdigits.lower(), k=n))}"


# ─────────────────────────────────────────────────────────────────────────────
# Connections
# ─────────────────────────────────────────────────────────────────────────────


def open_postgres(s: Settings):
    return psycopg2.connect(
        host=s.pg_host,
        port=s.pg_port,
        dbname=s.pg_db,
        user=s.pg_user,
        password=s.pg_password,
        connect_timeout=10,
    )


def open_mongo(s: Settings) -> MongoClient:
    return MongoClient(
        host=s.mongo_host,
        port=s.mongo_port,
        serverSelectionTimeoutMS=5000,
    )


def open_s3(s: Settings):
    return boto3.client(
        "s3",
        endpoint_url=s.s3_endpoint,
        aws_access_key_id=s.aws_access_key_id,
        aws_secret_access_key=s.aws_secret_access_key,
        region_name=s.aws_region,
        config=BotoConfig(signature_version="s3v4", retries={"max_attempts": 3}),
    )


# ─────────────────────────────────────────────────────────────────────────────
# Postgres (Ledger) — customers, products, orders
# ─────────────────────────────────────────────────────────────────────────────


def _sample_product_name() -> str:
    return f"{random.choice(PRODUCT_NAME_PREFIXES)}{random.choice(PRODUCT_NAME_SUFFIXES)}"


def _ensure_baseline_products(conn) -> int:
    """Seed a small product catalog if the table is empty.

    Without this, the first orders batch fails on the FK to products.
    """
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM products")
        (count,) = cur.fetchone()
        if count > 0:
            return 0
        rows = []
        for _ in range(12):
            rows.append(
                (
                    _sample_product_name(),
                    random.choice(PRODUCT_CATEGORIES),
                    Decimal(str(round(random.uniform(29, 999), 2))),
                    f"SKU-{uuid.uuid4().hex[:8].upper()}",
                )
            )
        psycopg2.extras.execute_values(
            cur,
            "INSERT INTO products (name, category, price, sku) VALUES %s ON CONFLICT (sku) DO NOTHING",
            rows,
        )
    conn.commit()
    return len(rows)


def _insert_customers(conn, n: int) -> int:
    rows = []
    for _ in range(n):
        first = fake.first_name()
        last = fake.last_name()
        rows.append(
            (
                f"{first} {last}",
                f"{first.lower()}.{last.lower()}.{uuid.uuid4().hex[:6]}@{fake.free_email_domain()}",
                random.choice(PLANS),
                fake.company(),
            )
        )
    with conn.cursor() as cur:
        psycopg2.extras.execute_values(
            cur,
            "INSERT INTO customers (name, email, plan, company) VALUES %s ON CONFLICT (email) DO NOTHING",
            rows,
        )
        inserted = cur.rowcount
    conn.commit()
    return inserted


def _insert_products(conn, n: int) -> int:
    rows = []
    for _ in range(n):
        rows.append(
            (
                _sample_product_name(),
                random.choice(PRODUCT_CATEGORIES),
                Decimal(str(round(random.uniform(29, 999), 2))),
                f"SKU-{uuid.uuid4().hex[:8].upper()}",
            )
        )
    with conn.cursor() as cur:
        psycopg2.extras.execute_values(
            cur,
            "INSERT INTO products (name, category, price, sku) VALUES %s ON CONFLICT (sku) DO NOTHING",
            rows,
        )
        inserted = cur.rowcount
    conn.commit()
    return inserted


def _insert_orders(conn, n: int) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM customers ORDER BY id DESC LIMIT 500")
        customer_ids = [r[0] for r in cur.fetchall()]
        cur.execute("SELECT id, price FROM products WHERE active = TRUE LIMIT 200")
        products = cur.fetchall()
        if not customer_ids or not products:
            return 0
        rows = []
        for _ in range(n):
            cid = random.choice(customer_ids)
            pid, price = random.choice(products)
            qty = random.randint(1, 5)
            amount = Decimal(str(round(float(price) * qty, 2)))
            rows.append((cid, pid, amount, qty, random.choice(ORDER_STATUSES)))
        psycopg2.extras.execute_values(
            cur,
            "INSERT INTO orders (customer_id, product_id, amount, quantity, status) VALUES %s",
            rows,
        )
        inserted = cur.rowcount
    conn.commit()
    return inserted


def generate_postgres(s: Settings, cycle: int) -> dict[str, int]:
    """Insert customers, occasional products and orders into Postgres."""
    with open_postgres(s) as conn:
        ensured = _ensure_baseline_products(conn) if cycle == 1 else 0
        n_customers = _insert_customers(conn, random.randint(2, 5))
        n_products = (
            _insert_products(conn, random.randint(1, 3)) if cycle % 5 == 0 else 0
        )
        n_orders = _insert_orders(conn, random.randint(5, 15))
    return {
        "customers": n_customers,
        "products": n_products + ensured,
        "orders": n_orders,
    }


# ─────────────────────────────────────────────────────────────────────────────
# MongoDB (Events) — event_logs, user_activity
# ─────────────────────────────────────────────────────────────────────────────


def _event_doc() -> dict[str, Any]:
    pipeline = random.choice(PIPELINES)
    status = random.choice(EVENT_STATUSES)
    is_hourly = pipeline.endswith("hourly")
    if status == "failed":
        severity = "critical"
        err = random.choice(ERROR_MESSAGES)
        records = 0
    elif status == "warning":
        severity = "warning"
        err = "Partial data — upstream source returned incomplete results"
        records = random.randint(100, 5000)
    else:
        severity = "info"
        err = None
        records = random.randint(1000, 100000)
    duration_range = (10, 120) if is_hourly else (30, 600)
    return {
        "pipeline_name": pipeline,
        "status": status,
        "error_message": err,
        "severity": severity,
        "duration_seconds": random.randint(*duration_range),
        "records_processed": records,
        "timestamp": datetime.now(UTC),
    }


def _activity_doc() -> dict[str, Any]:
    action = random.choice(USER_ACTIONS)
    if action == "query_executed":
        meta = {
            "query_type": random.choice(["SELECT", "INSERT", "UPDATE"]),
            "table": random.choice(["customers", "orders", "products", "fact_revenue"]),
            "rows_returned": random.randint(0, 10000),
            "execution_time_ms": random.randint(5, 2500),
        }
    elif action == "dashboard_viewed":
        meta = {
            "dashboard": random.choice(["Revenue Overview", "Customer Health", "Pipeline Monitor"]),
            "duration_seconds": random.randint(5, 600),
        }
    elif action == "export_requested":
        meta = {
            "format": random.choice(["csv", "json", "parquet"]),
            "row_count": random.randint(100, 50000),
        }
    elif action == "schema_browsed":
        meta = {"database": random.choice(["dataops", "warehouse"])}
    else:  # pipeline_triggered
        meta = {"pipeline": random.choice(PIPELINES), "trigger": "manual"}
    return {
        "user_id": random_id("usr"),
        "action": action,
        "metadata": meta,
        "session_id": random_id("sess"),
        "timestamp": datetime.now(UTC),
    }


def generate_mongo(s: Settings, cycle: int) -> dict[str, int]:
    client = open_mongo(s)
    try:
        db = client[s.mongo_db]
        n_events = random.randint(3, 8)
        n_activity = random.randint(5, 10)
        if n_events:
            db["event_logs"].insert_many([_event_doc() for _ in range(n_events)])
        if n_activity:
            db["user_activity"].insert_many([_activity_doc() for _ in range(n_activity)])
        return {"event_logs": n_events, "user_activity": n_activity}
    finally:
        client.close()


# ─────────────────────────────────────────────────────────────────────────────
# SeaweedFS (Data Lake) — daily summary CSV every 10th cycle
# ─────────────────────────────────────────────────────────────────────────────


def generate_seaweedfs(s: Settings, cycle: int) -> dict[str, int]:
    """Upload a daily-summary CSV. The aggregation is synthetic — proves the
    upload pipeline works without coupling to the live row counts."""
    buf = io.StringIO()
    buf.write("metric,value\n")
    buf.write(f"new_customers,{random.randint(50, 250)}\n")
    buf.write(f"new_orders,{random.randint(500, 2500)}\n")
    buf.write(f"failed_pipelines,{random.randint(0, 5)}\n")
    buf.write(f"total_revenue_brl,{round(random.uniform(10000, 250000), 2)}\n")
    key = f"reports/daily-summary-{datetime.now(UTC).strftime('%Y-%m-%dT%H%M%S')}.csv"
    s3 = open_s3(s)
    s3.put_object(
        Bucket=s.s3_bucket,
        Key=key,
        Body=buf.getvalue().encode("utf-8"),
        ContentType="text/csv",
    )
    return {"reports_uploaded": 1, "key": key}


# ─────────────────────────────────────────────────────────────────────────────
# Main loop
# ─────────────────────────────────────────────────────────────────────────────


async def run_cycle(s: Settings, cycle: int) -> None:
    """Fan out writes to all three stores concurrently. Per-store failures
    are isolated — one slow/broken store can't block the others."""
    pg_task = aretry(generate_postgres, s, cycle, label="postgres")
    mongo_task = aretry(generate_mongo, s, cycle, label="mongo")
    tasks: list[asyncio.Future] = [
        asyncio.create_task(pg_task),
        asyncio.create_task(mongo_task),
    ]
    upload_csv = cycle % 10 == 0
    if upload_csv:
        tasks.append(asyncio.create_task(aretry(generate_seaweedfs, s, cycle, label="seaweedfs")))

    results = await asyncio.gather(*tasks, return_exceptions=True)
    labels = ["postgres", "mongo"] + (["seaweedfs"] if upload_csv else [])
    for label, result in zip(labels, results, strict=True):
        if isinstance(result, Exception):
            log.error("cycle store failed", extra={"cycle": cycle, "store": label, "err": str(result)})
        else:
            log.info("cycle store ok", extra={"cycle": cycle, "store": label, **result})


async def main() -> int:
    s = Settings.from_env()
    log.info(
        "generator starting",
        extra={
            "interval_s": s.interval_seconds,
            "pg": f"{s.pg_host}:{s.pg_port}",
            "mongo": f"{s.mongo_host}:{s.mongo_port}",
            "s3": s.s3_endpoint,
            "bucket": s.s3_bucket,
        },
    )

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    cycle = 0
    while not stop.is_set():
        cycle += 1
        try:
            await run_cycle(s, cycle)
        except Exception as exc:  # noqa: BLE001 — surface but don't crash the loop
            log.exception("cycle failed", extra={"cycle": cycle, "err": str(exc)})

        # Sleep that wakes early on SIGTERM/SIGINT for clean shutdown.
        try:
            await asyncio.wait_for(stop.wait(), timeout=s.interval_seconds)
        except asyncio.TimeoutError:
            pass

    log.info("generator shutting down")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except (psycopg2.Error, PyMongoError, BotoCoreError, ClientError) as exc:
        log.exception("fatal infra error", extra={"err": str(exc)})
        sys.exit(1)
