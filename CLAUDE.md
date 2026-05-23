# CLAUDE.md — DataOps Knowledge Hub

This file is the **contract** between the developer and Claude Code for this project. Read it at the start of every session. Follow it.

---

## 1. Project Overview

The **DataOps Knowledge Hub** is a production-grade Enterprise RAG system that answers complex cross-domain questions by querying three heterogeneous data stores through intelligent routing. Unlike toy "PDF + vector DB" examples, it treats organizational knowledge as three distinct cognitive domains — **Ledger + Memory + Brain** — and uses LlamaIndex to decompose questions, route sub-queries to the appropriate engine, and synthesize a single validated answer.

| Domain | Role | Store | Engine |
|--------|------|-------|--------|
| **Ledger** | Factual truth — numbers, transactions, metrics | PostgreSQL | `NLSQLTableQueryEngine` (Text-to-SQL) |
| **Memory** | Historical context — documents, logs, policies | Qdrant | `VectorStoreIndex` (semantic search) |
| **Brain** | Connections — relationships, lineage, dependencies | Neo4j | `PropertyGraphIndex` (graph traversal) |

The end goal is a **FastAPI** service that exposes the RAG via HTTP, wrapped by an **MCP Server** so Claude Code (and other agents) can consume it as a tool in production.

---

## 2. Tech Stack

| Layer | Tech | Version |
|-------|------|---------|
| Orchestration | LlamaIndex | `>=0.12` |
| Contracts | Pydantic | `>=2.0` |
| API | FastAPI | `>=0.115` |
| Relational DB (Ledger) | PostgreSQL | `16` |
| Vector DB (Memory) | Qdrant | `latest` |
| Graph DB (Brain) | Neo4j | `5.x` |
| Object Storage | SeaweedFS | `latest` |
| Container Runtime | Docker Compose | `v2` |
| Agent Protocol | MCP (Model Context Protocol) | latest |
| Production Deploy | Railway | — |
| Language | Python | `>=3.11` |

---

## 3. Architecture Rules

These rules are non-negotiable. Violating them produces an unsafe or fragile system.

- **All LLM outputs MUST be validated through Pydantic models.** Use `llm.structured_predict()` or `as_structured_llm()` — never accept raw strings as final output.
- **Every query engine must return a typed response.** Domain engines return domain models; the API returns a `QueryResponse`.
- **Use `SubQuestionQueryEngine` for cross-domain queries.** It decomposes "Which enterprise customers had incidents and what downstream systems break?" into per-domain sub-questions.
- **Use `IngestionPipeline` for all ingestion** — never call `index.insert()` manually inside loops. Pipelines give us caching, transformations, and reproducibility.
- **Semantic chunking over fixed-size chunking** — prefer `SemanticSplitterNodeParser` to `SentenceSplitter`. Better retrieval quality outweighs the embedding cost.
- **All API endpoints must have request/response Pydantic models.** No untyped `dict` returns, no `Any`.
- **Three-domain separation must remain clean.** Don't put transactional data in Qdrant. Don't try to embed graph relationships as text.

---

## 4. Code Standards

- **Python `>=3.11`** — use `match`, `Self`, `TypeAlias`, etc.
- **`async`/`await` throughout.** FastAPI handlers and LlamaIndex `aquery()` are async — propagate the contract end-to-end.
- **Type hints on every function signature.** Including return types.
- **Docstrings on every public function and class.** One short paragraph: what it does + why it exists.
- **Dependency management via `pyproject.toml`** (PEP 621). No `requirements.txt`.
- **`src/` layout pattern** — package code lives under `src/dataops_hub/`, tests under `tests/`.
- **Environment variables via `.env`** — loaded by `pydantic-settings`. Never hardcode secrets, model names, or connection strings.

---

## 5. Project Structure

```
llama-index-rag-example/
├── CLAUDE.md                    # This file
├── README.md
├── Makefile                     # up / down / logs / ingest / query / test
├── pyproject.toml               # Dependencies (PEP 621)
├── .env.example                 # Template — committed
├── .env                         # Real secrets — gitignored
├── .gitignore
├── docker-compose.yml           # Postgres, Qdrant, Neo4j, SeaweedFS, Mongo
├── infra/
│   └── scripts/                 # SQL / Cypher / seed scripts
├── generator/                   # Data generator (Faker, continuous loop)
├── src/
│   ├── __init__.py
│   ├── schemas/                 # Pydantic domain + API models
│   ├── ingestion/               # IngestionPipeline + readers
│   ├── engines/                 # ledger.py, memory.py, brain.py
│   ├── api/
│   │   ├── __init__.py
│   │   └── routes/              # FastAPI routers
│   └── mcp/                     # MCP server wrapper
├── tests/                       # pytest + pytest-asyncio
├── docs/                        # Reference content (workshop material)
├── sketch/
│   └── plan.md                  # Architecture source of truth
└── prompts/                     # Numbered build prompts (1..N)
```

Cross-reference: see [sketch/plan.md](sketch/plan.md) for the canonical data-source schemas (Postgres tables, Mongo collections, Neo4j graph, SeaweedFS files).

---

## 6. Naming Conventions

| Element | Convention | Example |
|---------|-----------|---------|
| Files / modules | `snake_case.py` | `query_router.py` |
| Classes | `PascalCase` | `LedgerQueryEngine` |
| Functions / vars | `snake_case` | `build_ingestion_pipeline()` |
| Constants | `UPPER_SNAKE_CASE` | `DEFAULT_TOP_K` |
| Pydantic models | descriptive + suffix `Request`/`Response`/`Config` or domain noun | `QueryRequest`, `CustomerRecord` |
| API routes | `/kebab-case` | `POST /api/v1/query`, `GET /api/v1/health-check` |
| Docker services | `kebab-case` | `qdrant`, `data-generator` |
| Env vars | `UPPER_SNAKE_CASE` with prefix | `DATAOPS_POSTGRES_URL` |

---

## 7. Testing

- **Framework:** `pytest` + `pytest-asyncio`.
- **Run:** `pytest` from project root (config in `pyproject.toml`).
- **Test each engine independently before integration.** A failing Ledger engine should not be masked by a working Memory engine in routed tests.
- **End-to-end requirement:** at least one e2e test must issue a cross-domain question through `/query` and assert the response (a) validates against `QueryResponse`, and (b) contains contributions from all three domains.
- **In-memory vector stores are allowed only in tests.** Production code must use the real Qdrant container.
- **Mark integration tests** with `@pytest.mark.integration` so they can be skipped in fast loops.

---

## 8. Key References

| Source | What's there |
|--------|--------------|
| [sketch/plan.md](sketch/plan.md) | **Architecture source of truth** — schemas, build sequence, design decisions |
| [docs/](docs/) | Workshop reference content (W01 syllabus, conceptual material) |
| [prompts/](prompts/) | Numbered build prompts — execute one at a time, in order |
| LlamaIndex docs | https://docs.llamaindex.ai — use Context7 MCP for current API |
| Pydantic docs | https://docs.pydantic.dev/latest/ |
| FastAPI docs | https://fastapi.tiangolo.com |
| MCP spec | https://modelcontextprotocol.io |

When LlamaIndex or Pydantic API behavior is uncertain, **fetch current docs** (Context7 / ref-tools) rather than relying on training-data memory — both libraries evolve quickly.

---

## 9. Workflow

This project is built **prompt-by-prompt** through the files in [prompts/](prompts/):

1. Read the **next numbered prompt** in `prompts/` (e.g., `2-build-scaffold.md` after this one).
2. Execute **exactly one prompt per turn** — do not chain prompts on your own.
3. After completing a prompt, **summarize what was done** in 3–6 bullets: files created, key decisions, validation results.
4. **Wait for explicit confirmation** before moving to the next prompt. Never auto-advance.
5. If a prompt's requirements conflict with `sketch/plan.md`, surface the conflict — do not silently choose one.

---

## 10. Constraints (DO NOT)

- **Do NOT use LangChain.** This project uses LlamaIndex exclusively. No `langchain`, `langchain_*`, or `langgraph` imports.
- **Do NOT use ChromaDB or FAISS in production code.** Qdrant is the vector store. (FAISS/in-memory only allowed inside `tests/`.)
- **Do NOT hardcode model names** (e.g., `"gpt-4o"`, `"text-embedding-3-small"`). Read from env vars via `Settings`.
- **Do NOT hardcode connection strings, API keys, or secrets.** All from `.env`.
- **Do NOT build a frontend/UI.** API-only. The interface is HTTP + MCP. (Dify in W06 will provide the no-code UI later.)
- **Do NOT skip Pydantic validation** on LLM output, even for "internal" engines.
- **Do NOT mix domains** — Ledger queries don't go through Qdrant; Memory queries don't hit Postgres directly.
- **Do NOT proceed past a failing health check.** If `docker compose up` reports an unhealthy service, fix it before continuing.
