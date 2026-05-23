"""MCP server — exposes the Knowledge Hub as MCP tools for AI agents.

Entrypoint: `python -m src.mcp.run` (or the `dataops-mcp` console script).
"""

from src.mcp.server import run_server, server

__all__ = ["run_server", "server"]
