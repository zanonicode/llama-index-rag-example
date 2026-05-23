"""MCP server — wraps the FastAPI app as MCP tools for Claude Code et al.

The server speaks JSON-RPC over stdio. Each tool handler proxies to the
running FastAPI service at API_BASE_URL — there is no in-process router
here; we are a thin protocol adapter.

Note on the package name: this module is `src.mcp.server`, not `mcp.server`.
When we do `from mcp.server import Server`, Python's import machinery
walks `sys.modules` and `sys.path` — since our package is registered as
`src.mcp` (not `mcp`), the top-level `mcp` resolves to the PyPI package
as intended. If `src/` is ever added to `sys.path` directly, that
invariant breaks; renaming this package to `src.mcp_server` would be
the safer long-term fix.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

log = logging.getLogger("mcp-server")

API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000").rstrip("/")
QUERY_TIMEOUT_S = 60.0
ADMIN_TIMEOUT_S = 10.0

server: Server = Server("dataops-knowledge-hub")


# ─────────────────────────────────────────────────────────────────────────────
# Tool definitions
# ─────────────────────────────────────────────────────────────────────────────


_TOOLS: list[Tool] = [
    Tool(
        name="query_knowledge_hub",
        description=(
            "Query the DataOps Knowledge Hub — an enterprise RAG system that searches across "
            "3 data stores: PostgreSQL (factual/numerical data about customers, orders, products), "
            "Qdrant (policies, SLAs, runbooks, incident logs), and Neo4j (pipeline lineage, "
            "table dependencies, team ownership). "
            "The system automatically routes your question to the appropriate engine(s) and "
            "returns a synthesized answer with sources and recommendations."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "Natural language question about the data platform",
                },
                "sources": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["ledger", "memory", "brain"]},
                    "description": "Optional: restrict search to specific engines. Omit to search all.",
                },
            },
            "required": ["question"],
        },
    ),
    Tool(
        name="check_platform_health",
        description=(
            "Check the health status of all services in the DataOps Knowledge Hub: "
            "PostgreSQL, Qdrant, Neo4j, MongoDB, and SeaweedFS. "
            "Returns the status of each service and overall platform health."
        ),
        inputSchema={
            "type": "object",
            "properties": {},
            "required": [],
        },
    ),
    Tool(
        name="trigger_ingestion",
        description=(
            "Trigger a re-ingestion of all data sources (SeaweedFS documents + MongoDB logs) "
            "into the Memory engine (Qdrant). Use this after new documents have been added "
            "or when you want to refresh the search index."
        ),
        inputSchema={
            "type": "object",
            "properties": {},
            "required": [],
        },
    ),
]


@server.list_tools()
async def list_tools() -> list[Tool]:
    return _TOOLS


# ─────────────────────────────────────────────────────────────────────────────
# Tool handlers
# ─────────────────────────────────────────────────────────────────────────────


def _http_error(operation: str, exc: Exception) -> list[TextContent]:
    msg = (
        f"Could not reach the DataOps API at {API_BASE_URL} while running `{operation}`.\n"
        f"Error: {exc}\n\n"
        f"Hint: make sure the FastAPI app is up (`make serve` or `docker compose up app`)."
    )
    log.warning("%s — %s", operation, exc)
    return [TextContent(type="text", text=msg)]


async def _handle_query(arguments: dict[str, Any]) -> list[TextContent]:
    question = arguments.get("question")
    if not question:
        return [TextContent(type="text", text="Missing required argument: `question`.")]
    payload: dict[str, Any] = {"question": question}
    if "sources" in arguments and arguments["sources"]:
        payload["sources"] = arguments["sources"]

    try:
        async with httpx.AsyncClient(timeout=QUERY_TIMEOUT_S) as client:
            r = await client.post(f"{API_BASE_URL}/api/v1/query", json=payload)
            r.raise_for_status()
            data = r.json()
    except httpx.HTTPError as exc:
        return _http_error("query_knowledge_hub", exc)

    lines: list[str] = [
        f"## Answer\n\n{data.get('answer', '(no answer)')}\n",
    ]
    if data.get("recommendation"):
        lines.append(f"## Recommendation\n\n{data['recommendation']}\n")
    if data.get("sub_questions"):
        lines.append("## Sub-questions\n")
        for sq in data["sub_questions"]:
            lines.append(f"- {sq}")
        lines.append("")
    lines.append("## Sources consulted\n")
    for src in data.get("sources_consulted", []):
        lines.append(
            f"- **{src.get('source', '?')}** ({src.get('data_store', '?')}) — "
            f"confidence {src.get('confidence', 0):.2f}"
        )
        if summary := src.get("result_summary"):
            lines.append(f"  - {summary}")
        if query_used := src.get("query_used"):
            lines.append(f"  - Query: `{query_used}`")
    if (pt := data.get("processing_time_ms")) is not None:
        lines.append(f"\n_Processing time: {pt:.0f} ms_")
    return [TextContent(type="text", text="\n".join(lines))]


async def _handle_health() -> list[TextContent]:
    try:
        async with httpx.AsyncClient(timeout=ADMIN_TIMEOUT_S) as client:
            r = await client.get(f"{API_BASE_URL}/health")
            r.raise_for_status()
            data = r.json()
    except httpx.HTTPError as exc:
        return _http_error("check_platform_health", exc)

    lines: list[str] = [
        f"## Platform health: **{data.get('status', '?')}**\n",
        f"_Version {data.get('version', '?')} · uptime {data.get('uptime_seconds', 0):.0f}s_\n",
        "## Services\n",
    ]
    for svc, status in (data.get("services") or {}).items():
        marker = "[OK]" if status == "healthy" else "[!!]" if status == "unhealthy" else "[~~]"
        lines.append(f"- {marker} **{svc}** — {status}")
    return [TextContent(type="text", text="\n".join(lines))]


async def _handle_ingest() -> list[TextContent]:
    try:
        async with httpx.AsyncClient(timeout=ADMIN_TIMEOUT_S) as client:
            r = await client.post(f"{API_BASE_URL}/api/v1/ingest")
            r.raise_for_status()
            data = r.json()
    except httpx.HTTPError as exc:
        return _http_error("trigger_ingestion", exc)

    text = (
        f"## Ingestion: **{data.get('status', '?')}**\n\n"
        f"{data.get('message', '')}"
    )
    return [TextContent(type="text", text=text)]


@server.call_tool()
async def call_tool(name: str, arguments: dict[str, Any] | None) -> list[TextContent]:
    args = arguments or {}
    if name == "query_knowledge_hub":
        return await _handle_query(args)
    if name == "check_platform_health":
        return await _handle_health()
    if name == "trigger_ingestion":
        return await _handle_ingest()
    return [TextContent(type="text", text=f"Unknown tool: {name!r}")]


# ─────────────────────────────────────────────────────────────────────────────
# Entrypoint
# ─────────────────────────────────────────────────────────────────────────────


async def run_server() -> None:
    """Run the MCP server, reading/writing on stdio."""
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )
