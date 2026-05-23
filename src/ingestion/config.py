"""Ingestion pipeline configuration — env-driven, Pydantic-v2-style."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class IngestionConfig(BaseSettings):
    """Settings loaded from environment / .env file.

    Field names are case-insensitively mapped to env vars, so
    `openai_api_key` reads `OPENAI_API_KEY`, etc.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        case_sensitive=False,
    )

    # LLM
    openai_api_key: str
    llm_model: str = "gpt-4.1-mini"
    embedding_model: str = "text-embedding-3-small"

    # Qdrant (Memory)
    qdrant_host: str = "localhost"
    qdrant_port: int = 6333
    qdrant_collection: str = "dataops-memory"

    # SeaweedFS (Data Lake)
    seaweedfs_host: str = "localhost"
    seaweedfs_port: int = 8333
    seaweedfs_bucket: str = "dataops-lake"
    aws_access_key_id: str = "any"
    aws_secret_access_key: str = "any"
    aws_default_region: str = "us-east-1"

    # MongoDB (Events)
    mongo_host: str = "localhost"
    mongo_port: int = 27017
    mongo_db: str = "dataops"

    # Pipeline tuning
    chunk_size: int = 512
    chunk_overlap: int = 50
    mongo_lookback_hours: int = 24
    mongo_event_limit: int = 200
    mongo_activity_limit: int = 200
