"""HTTP routers — query, health, ingest."""

from src.api.routes import health, ingest, query

__all__ = ["health", "ingest", "query"]
