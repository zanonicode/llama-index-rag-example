"""Integration tests — require the full stack running.

Prerequisites:
- `make up` (infra healthy)
- `make ingest` (Qdrant collection populated)
- `make serve` for API tests (FastAPI on :8000)

Skip with `pytest -m 'not integration'`.
"""
