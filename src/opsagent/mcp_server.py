"""MCP server exposing the same three tools (official `mcp` Python SDK, v2 `MCPServer`).

Run over stdio (for Claude Desktop / IDE clients):     opsagent-mcp
Run over Streamable HTTP (used by docker compose):     opsagent-mcp --http --port 8001

The MCP functions are thin wrappers over the shared ToolRegistry, so the guardrails (read-only SQL,
argument validation, timeouts) are identical to the HTTP agent's.
"""

from __future__ import annotations

import argparse
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError as MCPToolError

from opsagent.config import Settings
from opsagent.db import ensure_db
from opsagent.tools import ToolRegistry, build_registry


def build_mcp_server(settings: Settings | None = None) -> MCPServer:
    settings = settings or Settings.from_env()
    ensure_db(settings.db_path)
    registry = build_registry(settings)
    server = MCPServer(
        "opsagent",
        instructions="Ops tools: read-only SQL over an incidents DB, service log search, runbook lookup.",
    )

    async def run(name: str, args: dict[str, Any]) -> Any:
        result = await registry.call(name, {k: v for k, v in args.items() if v is not None})
        if not result.ok:
            # MCP ToolError -> CallToolResult(is_error=True) carrying this message to the client.
            raise MCPToolError(result.error)
        return result.data

    @server.tool(description=_desc(registry, "sql_query"))
    async def sql_query(query: str) -> dict[str, Any]:
        return await run("sql_query", {"query": query})

    @server.tool(description=_desc(registry, "search_logs"))
    async def search_logs(
        query: str, service: str | None = None, level: str | None = None, limit: int | None = None
    ) -> dict[str, Any]:
        return await run("search_logs", {"query": query, "service": service, "level": level, "limit": limit})

    @server.tool(description=_desc(registry, "lookup_runbook"))
    async def lookup_runbook(topic: str) -> dict[str, Any]:
        return await run("lookup_runbook", {"topic": topic})

    return server


def _desc(registry: ToolRegistry, name: str) -> str:
    return registry.get(name).description


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="opsagent MCP server")
    parser.add_argument("--http", action="store_true", help="serve Streamable HTTP instead of stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args(argv)
    server = build_mcp_server()
    if args.http:
        server.run(transport="streamable-http", host=args.host, port=args.port)
    else:
        server.run()


if __name__ == "__main__":
    main()
