"""Read-only SQL tool over the incidents database.

Defence in depth, each layer enough on its own to stop a write:
1. Text check: one statement, must start with SELECT or WITH.
2. The connection is opened read-only (`mode=ro` URI).
3. An SQLite authorizer allows only read actions (SELECT, READ, FUNCTION, RECURSIVE).
Plus a row cap and a wall-clock deadline enforced inside SQLite via a progress handler.
"""

from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from opsagent.tools.base import ToolError

DESCRIPTION = (
    "Run a read-only SQL SELECT against the incidents SQLite database. "
    "Tables: services(name, team, tier) and incidents(id, title, service, severity ['SEV1'|'SEV2'|'SEV3'], "
    "status ['open'|'mitigated'|'resolved'], started_at, resolved_at, root_cause). "
    "Timestamps are ISO-8601 UTC text; use julianday() for durations. Only SELECT/WITH is allowed."
)

PARAMETERS = {
    "type": "object",
    "properties": {"query": {"type": "string", "description": "A single SQL SELECT statement."}},
    "required": ["query"],
}

_READ_PREFIX = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)
_ALLOWED_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}


def check_read_only(query: str) -> str:
    """Return the normalised query or raise ToolError if it is not a single SELECT/WITH statement."""
    q = query.strip().rstrip(";").strip()
    if not q:
        raise ToolError("query is empty")
    if ";" in q:
        # Conservative: also rejects ';' inside string literals. Fine for an ops assistant.
        raise ToolError("only a single statement is allowed")
    if not _READ_PREFIX.match(q):
        raise ToolError("only read-only SELECT queries are allowed")
    return q


def _authorizer(action: int, *_: Any) -> int:
    return sqlite3.SQLITE_OK if action in _ALLOWED_ACTIONS else sqlite3.SQLITE_DENY


def run_sql(db_path: Path, query: str, *, row_limit: int = 50, timeout_s: float = 5.0) -> dict[str, Any]:
    q = check_read_only(query)
    uri = f"file:{Path(db_path).resolve()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=timeout_s)
    except sqlite3.OperationalError as exc:
        raise ToolError(f"database unavailable: {exc}") from exc
    deadline = time.monotonic() + timeout_s
    try:
        conn.set_authorizer(_authorizer)
        # Called every 1000 VM instructions; a non-zero return interrupts the query.
        conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        cur = conn.execute(q)
        rows = cur.fetchmany(row_limit + 1)
        columns = [d[0] for d in cur.description or []]
    except sqlite3.DatabaseError as exc:
        msg = str(exc)
        if msg == "interrupted":
            msg = f"query exceeded {timeout_s:g}s and was cancelled"
        raise ToolError(f"SQL error: {msg}") from exc
    finally:
        conn.close()
    truncated = len(rows) > row_limit
    rows = rows[:row_limit]
    return {"columns": columns, "rows": [list(r) for r in rows], "row_count": len(rows), "truncated": truncated}
