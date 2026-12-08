from __future__ import annotations

import sqlite3

import pytest

from opsagent.tools.base import ToolError
from opsagent.tools.sql import check_read_only, run_sql


def test_select_returns_columns_and_rows(settings):
    out = run_sql(settings.db_path, "SELECT COUNT(*) AS n FROM incidents WHERE status = 'open'")
    assert out == {"columns": ["n"], "rows": [[4]], "row_count": 1, "truncated": False}


def test_with_cte_is_allowed(settings):
    out = run_sql(settings.db_path, "WITH s AS (SELECT service FROM incidents) SELECT COUNT(DISTINCT service) FROM s;")
    assert out["rows"] == [[5]]


@pytest.mark.parametrize(
    "query",
    [
        "DELETE FROM incidents",
        "UPDATE incidents SET status = 'resolved'",
        "INSERT INTO services VALUES ('x', 'y', 1)",
        "DROP TABLE incidents",
        "PRAGMA writable_schema = 1",
        "ATTACH DATABASE '/tmp/x.db' AS x",
        "  delete from incidents",
        "/* sneaky */ DELETE FROM incidents",
    ],
)
def test_non_select_rejected_by_text_check(query):
    with pytest.raises(ToolError, match="read-only SELECT"):
        check_read_only(query)


def test_stacked_statements_rejected():
    with pytest.raises(ToolError, match="single statement"):
        check_read_only("SELECT 1; DROP TABLE incidents")


def test_empty_query_rejected():
    with pytest.raises(ToolError, match="empty"):
        check_read_only("   ;  ")


def test_write_hidden_in_cte_is_blocked_by_authorizer(settings):
    # Passes the text check (starts with WITH) but the authorizer/read-only connection must stop it.
    with pytest.raises(ToolError, match="SQL error"):
        run_sql(settings.db_path, "WITH x AS (SELECT 1) DELETE FROM incidents")
    with sqlite3.connect(settings.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0] == 18


def test_row_limit_truncates(settings):
    out = run_sql(settings.db_path, "SELECT id FROM incidents ORDER BY id", row_limit=5)
    assert out["row_count"] == 5 and out["truncated"] is True
    assert out["rows"] == [[1], [2], [3], [4], [5]]


def test_runaway_query_is_cancelled_at_deadline(settings):
    infinite = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT MAX(x) FROM c"
    with pytest.raises(ToolError, match="cancelled"):
        run_sql(settings.db_path, infinite, timeout_s=0.2)


def test_sql_syntax_error_is_reported(settings):
    with pytest.raises(ToolError, match="no such table"):
        run_sql(settings.db_path, "SELECT * FROM nope")
