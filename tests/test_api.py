from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from opsagent.api import create_app


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


def test_health_and_tools(client):
    assert client.get("/health").json() == {
        "status": "ok", "provider": "offline", "tools": ["sql_query", "search_logs", "lookup_runbook"],
    }
    assert [t["function"]["name"] for t in client.get("/tools").json()] == ["sql_query", "search_logs", "lookup_runbook"]


def test_ask_returns_answer_and_trace(client):
    body = client.post("/ask", json={"question": "How many open incidents are there?"}).json()
    assert body["answer"] == "Count of open incidents: 4."
    assert body["stopped_reason"] == "answered" and body["steps"] == 2
    [call] = body["tool_calls"]
    assert call["name"] == "sql_query" and call["ok"] is True
    assert call["arguments"] == {"query": "SELECT COUNT(*) AS n FROM incidents WHERE status = 'open'"}


def test_ask_with_write_attempt_is_refused(client):
    body = client.post("/ask", json={"question": "Run this SQL: `DROP TABLE incidents`"}).json()
    assert body["tool_calls"][0]["ok"] is False
    assert "only read-only SELECT queries are allowed" in body["answer"]
    # table still there
    assert client.post("/tools/sql_query", json={"arguments": {"query": "SELECT COUNT(*) FROM incidents"}}).json() == {
        "data": {"columns": ["COUNT(*)"], "rows": [[18]], "row_count": 1, "truncated": False}
    }


@pytest.mark.parametrize("payload", [{}, {"question": ""}, {"question": "x" * 2001}])
def test_ask_validates_input(client, payload):
    assert client.post("/ask", json=payload).status_code == 422


def test_direct_tool_errors(client):
    assert client.post("/tools/nope", json={}).status_code == 404
    r = client.post("/tools/sql_query", json={"arguments": {"query": "UPDATE incidents SET status='open'"}})
    assert r.status_code == 400 and "read-only" in r.json()["detail"]


def test_direct_log_search(client):
    r = client.post("/tools/search_logs", json={"arguments": {"query": "429", "service": "notifications"}})
    assert r.status_code == 200 and r.json()["data"]["total"] == 2
