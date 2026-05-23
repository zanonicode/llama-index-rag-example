"""Pydantic v2 schemas — the contracts that govern every input and output.

Three modules, three concerns:
- domain.py  : business entities (Customer, Order, PipelineEvent, ...)
- query.py   : LlamaIndex structured-output targets (LedgerQueryResult, ...)
- api.py     : FastAPI request/response models (QueryRequest, QueryResponse, ...)
"""

from src.schemas.domain import *  # noqa: F401, F403
from src.schemas.query import *  # noqa: F401, F403
from src.schemas.api import *  # noqa: F401, F403
