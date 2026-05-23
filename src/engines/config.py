"""Shared configuration + LlamaIndex global wiring for the three query engines."""

from __future__ import annotations

from llama_index.core import Settings
from llama_index.embeddings.openai import OpenAIEmbedding
from llama_index.llms.openai import OpenAI
from pydantic_settings import BaseSettings, SettingsConfigDict


class EngineConfig(BaseSettings):
    """Connection + model settings for Ledger / Memory / Brain engines."""

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        case_sensitive=False,
    )

    # LLM
    openai_api_key: str
    llm_model: str = "gpt-4.1-mini"
    embedding_model: str = "text-embedding-3-small"

    # PostgreSQL (Ledger)
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "dataops"
    postgres_user: str = "dataops"
    postgres_password: str = "dataops123"

    # Qdrant (Memory)
    qdrant_host: str = "localhost"
    qdrant_port: int = 6333
    qdrant_collection: str = "dataops-memory"

    # Neo4j (Brain)
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "dataops123"

    # Query-time tuning
    memory_top_k: int = 5
    query_timeout_seconds: int = 30

    @property
    def postgres_connection_string(self) -> str:
        return (
            f"postgresql+psycopg2://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


def configure_llamaindex(config: EngineConfig) -> tuple[OpenAI, OpenAIEmbedding]:
    """Set LlamaIndex's process-wide LLM + embed model.

    Idempotent — safe to call from each engine's __init__.
    """
    llm = OpenAI(model=config.llm_model, api_key=config.openai_api_key)
    embed = OpenAIEmbedding(model=config.embedding_model, api_key=config.openai_api_key)
    Settings.llm = llm
    Settings.embed_model = embed
    return llm, embed
