"""Domain models — business entities surfaced from the three stores.

Used both as ingestion-time structured-extraction targets and as
output schemas for the per-domain query engines.
"""

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


# ─────────────────────────────────────────────────────────────────────────────
# Enums — constrain what the LLM (or a sloppy caller) can produce
# ─────────────────────────────────────────────────────────────────────────────


class CustomerPlan(str, Enum):
    FREE = "free"
    PRO = "pro"
    ENTERPRISE = "enterprise"


class OrderStatus(str, Enum):
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"
    REFUNDED = "refunded"


class PipelineStatus(str, Enum):
    COMPLETED = "completed"
    FAILED = "failed"
    WARNING = "warning"


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


# ─────────────────────────────────────────────────────────────────────────────
# Ledger entities (Postgres)
# ─────────────────────────────────────────────────────────────────────────────


class Customer(BaseModel):
    """A customer entity from the Ledger (PostgreSQL)."""

    id: int = Field(description="Auto-increment primary key from customers table")
    name: str = Field(description="Full customer name")
    email: str = Field(description="Customer email address — unique across the table")
    plan: CustomerPlan = Field(description="Subscription tier: free, pro, or enterprise")
    company: Optional[str] = Field(default=None, description="Company name, if known")
    created_at: datetime = Field(description="When the customer record was created")


class Order(BaseModel):
    """An order entity from the Ledger (PostgreSQL)."""

    id: int = Field(description="Auto-increment primary key from orders table")
    customer_id: int = Field(description="FK to customers.id")
    product_id: int = Field(description="FK to products.id")
    amount: float = Field(description="Order total in BRL")
    quantity: int = Field(description="Number of units ordered")
    status: OrderStatus = Field(description="Lifecycle status: pending, completed, failed, refunded")
    created_at: datetime = Field(description="When the order was placed")


# ─────────────────────────────────────────────────────────────────────────────
# Memory entity (Mongo → Qdrant)
# Note: originates in MongoDB; indexed into Memory via Qdrant for semantic
# retrieval. The store of record is Mongo; the retrieval store is Qdrant.
# ─────────────────────────────────────────────────────────────────────────────


class PipelineEvent(BaseModel):
    """A pipeline-execution event (sourced from MongoDB event_logs)."""

    pipeline_name: str = Field(description="Name of the pipeline that emitted the event")
    status: PipelineStatus = Field(description="Outcome: completed, failed, or warning")
    error_message: Optional[str] = Field(
        default=None,
        description="Error text when status=failed; null for successful runs",
    )
    severity: Severity = Field(description="Severity derived from status: info / warning / critical")
    duration_seconds: int = Field(description="Wall-clock duration of the pipeline run")
    records_processed: int = Field(description="Row count processed (0 if the run failed)")
    timestamp: datetime = Field(description="UTC timestamp when the event was recorded")


# ─────────────────────────────────────────────────────────────────────────────
# Brain entities (Neo4j)
# ─────────────────────────────────────────────────────────────────────────────


class PipelineNode(BaseModel):
    """A pipeline node from the Brain (Neo4j)."""

    name: str = Field(description="Unique pipeline identifier (e.g. etl_billing_daily)")
    schedule: str = Field(description="Cron expression describing when the pipeline runs")
    owner: str = Field(description="Owning team — matches a Team.name in the graph")
    sla_minutes: int = Field(description="Maximum allowed run latency before SLA breach")


class TableNode(BaseModel):
    """A table node from the Brain (Neo4j).

    The graph property is literally `schema`, which is a reserved name in
    Pydantic (BaseModel.schema() in v1). We expose it as `schema_name` in
    Python while accepting both forms at construction time.
    """

    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(description="Table name (e.g. customers, orders, fact_revenue)")
    schema_name: str = Field(alias="schema", description="Database schema (public, analytics, ...)")
    database: str = Field(description="Database the table lives in")
    row_count: int = Field(description="Approximate row count from the graph snapshot")


class DependencyChain(BaseModel):
    """Represents downstream dependencies of a pipeline or table."""

    source: str = Field(description="The originating pipeline or table name")
    downstream_pipelines: list[str] = Field(
        default_factory=list,
        description="Pipelines that consume from `source`",
    )
    downstream_tables: list[str] = Field(
        default_factory=list,
        description="Tables written by pipelines downstream of `source`",
    )
    downstream_dashboards: list[str] = Field(
        default_factory=list,
        description="Dashboards that visualize downstream tables",
    )
    impacted_teams: list[str] = Field(
        default_factory=list,
        description="Teams that own anything in the downstream chain",
    )


__all__ = [
    # enums
    "CustomerPlan",
    "OrderStatus",
    "PipelineStatus",
    "Severity",
    # entities
    "Customer",
    "Order",
    "PipelineEvent",
    "PipelineNode",
    "TableNode",
    "DependencyChain",
]
