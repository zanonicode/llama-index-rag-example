"""Three per-domain query engines — each owns one data store and one retrieval style.

| Engine        | Store      | Retrieval                |
|---------------|------------|--------------------------|
| LedgerEngine  | Postgres   | Text-to-SQL              |
| MemoryEngine  | Qdrant     | Vector similarity search |
| BrainEngine   | Neo4j      | LLM-generated Cypher     |

Each engine exposes an async `query(question: str)` that returns a Pydantic-
validated result from `src.schemas.query`.
"""

from src.engines.brain import BrainEngine
from src.engines.config import EngineConfig, configure_llamaindex
from src.engines.ledger import LedgerEngine
from src.engines.memory import MemoryEngine
from src.engines.router import RouterEngine

__all__ = [
    "EngineConfig",
    "configure_llamaindex",
    "LedgerEngine",
    "MemoryEngine",
    "BrainEngine",
    "RouterEngine",
]
