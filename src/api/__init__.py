"""FastAPI application — wraps the RouterEngine as a REST API.

Run with: `make serve` (or `uvicorn src.api.main:app`).
"""

from src.api.app import create_app

__all__ = ["create_app"]
