"""Shared pytest fixtures.

Unit tests build their own configs inline (no infra needed). Integration
tests use the session-scoped `config` fixture which reads from `.env`.
"""

from __future__ import annotations

import os

import pytest


@pytest.fixture(scope="session")
def config():
    """Real config loaded from .env — used by integration tests.

    `EngineConfig` is imported inside the fixture (not at module-top) so
    that pure-schema unit tests can collect and run without the heavy
    llama_index / qdrant / neo4j deps being installed.

    No placeholder for OPENAI_API_KEY — pydantic-settings prefers env
    vars over the .env file, so a placeholder set in os.environ would
    shadow the real value in .env. If the key is missing entirely,
    EngineConfig() will raise ValidationError with a clear message.
    """
    from src.engines.config import EngineConfig

    return EngineConfig()
