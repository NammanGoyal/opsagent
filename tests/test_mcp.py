"""MCP server tests: the SDK's in-process client, plus one real stdio subprocess."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters

import opsagent
from opsagent.mcp_server import build_mcp_server


@pytest.fixture
def server(settings):
    return build_mcp_server(settings)


async def test_lists_same_tools_as_registry(server, registry):
    async with Client(server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert sorted(tools) == sorted(registry.names)
    for name in registry.names:
        spec = registry.get(name)
        assert tools[name].description == spec.description
        assert sorted(tools[name].input_schema.get("required", [])) == sorted(spec.parameters["required"])
        assert set(tools[name].input_schema["properties"]) == set(spec.parameters["properties"])


async def test_call_sql_query(server):
    async with Client(server) as client:
        result = await client.call_tool("sql_query", {"query": "SELECT COUNT(*) AS n FROM incidents WHERE severity = 'SEV1'"})
    assert result.is_error is False
    assert result.structured_content == {"columns": ["n"], "rows": [[4]], "row_count": 1, "truncated": False}
    assert json.loads(result.content[0].text)["rows"] == [[4]]


async def test_call_search_logs_with_optional_args(server):
    async with Client(server) as client:
        result = await client.call_tool("search_logs", {"query": "invalid_grant", "service": "auth", "limit": 2})
    assert result.is_error is False
    assert result.structured_content["total"] == 3 and len(result.structured_content["matches"]) == 2


async def test_write_query_is_an_mcp_tool_error(server):
    async with Client(server) as client:
        result = await client.call_tool("sql_query", {"query": "DELETE FROM incidents"})
    assert result.is_error is True
    assert "only read-only SELECT queries are allowed" in result.content[0].text


async def test_runbook_lookup(server):
    async with Client(server) as client:
        result = await client.call_tool("lookup_runbook", {"topic": "TLS certificate expired"})
    assert result.structured_content["match"]["id"] == "tls-certificate-expiry"


async def test_stdio_entrypoint_end_to_end(settings):
    """Launch the real `python -m opsagent.mcp_server` process and talk to it over stdio."""
    src_dir = str(Path(opsagent.__file__).parents[1])  # works for editable and non-editable installs
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "opsagent.mcp_server"],
        env={**os.environ, "OPSAGENT_DB_PATH": str(settings.db_path),
             "PYTHONPATH": os.pathsep.join(filter(None, [src_dir, os.environ.get("PYTHONPATH")]))},
    )
    async with Client(params) as client:
        names = sorted(t.name for t in (await client.list_tools()).tools)
        result = await client.call_tool("sql_query", {"query": "SELECT COUNT(*) FROM incidents"})
    assert names == ["lookup_runbook", "search_logs", "sql_query"]
    assert result.structured_content["rows"] == [[18]]
