"""MCP server entrypoint — `python -m src.mcp.run` (or via the `dataops-mcp` script)."""

from __future__ import annotations

import asyncio

from src.mcp.server import run_server


def main() -> None:
    """Sync entrypoint so pip-installed scripts can dispatch to it."""
    asyncio.run(run_server())


if __name__ == "__main__":
    main()
