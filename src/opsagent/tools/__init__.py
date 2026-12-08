"""The three agent tools, bound to concrete settings."""

from __future__ import annotations

from functools import partial

from opsagent.config import Settings
from opsagent.tools import logs, runbooks, sql
from opsagent.tools.base import Tool, ToolError, ToolRegistry, ToolResult

__all__ = ["Tool", "ToolError", "ToolRegistry", "ToolResult", "build_registry"]


def build_registry(settings: Settings) -> ToolRegistry:
    return ToolRegistry(
        [
            Tool(
                "sql_query",
                sql.DESCRIPTION,
                sql.PARAMETERS,
                partial(sql.run_sql, settings.db_path, row_limit=settings.sql_row_limit,
                        timeout_s=settings.tool_timeout_s),
            ),
            Tool("search_logs", logs.DESCRIPTION, logs.PARAMETERS, partial(logs.search_logs, settings.log_dir)),
            Tool(
                "lookup_runbook",
                runbooks.DESCRIPTION,
                runbooks.PARAMETERS,
                partial(runbooks.lookup_runbook, settings.runbook_dir),
            ),
        ],
        timeout_s=settings.tool_timeout_s,
    )
