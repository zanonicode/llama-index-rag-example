"""Uvicorn entrypoint — `python -m src.api.main` or `uvicorn src.api.main:app`."""

from __future__ import annotations

import logging

import uvicorn

from src.api.app import create_app

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)

app = create_app()


if __name__ == "__main__":
    uvicorn.run(
        "src.api.main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        log_level="info",
    )
