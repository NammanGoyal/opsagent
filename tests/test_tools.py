from __future__ import annotations

import time

import pytest

from opsagent.tools.base import Tool, ToolError, ToolRegistry
from opsagent.tools.logs import search_logs
from opsagent.tools.runbooks import lookup_runbook


# --- search_logs -----------------------------------------------------------------------------------------------

def test_search_logs_filters_by_service_and_level(settings):
    out = search_logs(settings.log_dir, "", service="checkout", level="ERROR")
    assert out["total"] == 3
    assert all(m["service"] == "checkout" and m["level"] == "ERROR" for m in out["matches"])
    # newest first
    assert out["matches"][0]["message"].startswith("No space left on device while writing /tmp")


def test_search_logs_is_case_insensitive_across_services(settings):
    out = search_logs(settings.log_dir, "CONNECTION POOL")
    assert out["total"] == 2
    assert {m["service"] for m in out["matches"]} == {"payments"}


def test_search_logs_limit_and_unknown_service(settings):
    assert len(search_logs(settings.log_dir, "", limit=3)["matches"]) == 3
    with pytest.raises(ToolError, match="unknown service"):
        search_logs(settings.log_dir, "x", service="billing")
    with pytest.raises(ToolError, match="limit"):
        search_logs(settings.log_dir, "x", limit=500)


# --- lookup_runbook --------------------------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("topic", "expected_id"),
    [
        ("database connection pool exhausted", "db-connection-pool"),
        ("No space left on device", "disk-full"),
        ("certificate expires soon", "tls-certificate-expiry"),
        ("how do I roll back a deploy", "deploy-rollback"),
        ("sms provider returning 429", "rate-limiting"),
        ("token refresh failed: invalid_grant", "auth-token-errors"),
    ],
)
def test_lookup_runbook_picks_expected(settings, topic, expected_id):
    assert lookup_runbook(settings.runbook_dir, topic)["match"]["id"] == expected_id


def test_lookup_runbook_no_match_and_empty(settings):
    assert lookup_runbook(settings.runbook_dir, "banana smoothie recipe")["match"] is None
    with pytest.raises(ToolError):
        lookup_runbook(settings.runbook_dir, "how do I fix the")


# --- registry --------------------------------------------------------------------------------------------------

async def test_registry_validates_arguments(registry):
    assert (await registry.call("sql_query", {})).error == "missing required argument(s): query"
    assert "unexpected argument" in (await registry.call("sql_query", {"query": "SELECT 1", "x": 1})).error
    assert "must be of type string" in (await registry.call("sql_query", {"query": 42})).error
    assert "must be one of" in (await registry.call("search_logs", {"query": "", "level": "FATAL"})).error
    assert "unknown tool" in (await registry.call("rm_rf", {})).error


async def test_registry_returns_guardrail_error_not_exception(registry):
    res = await registry.call("sql_query", {"query": "DROP TABLE incidents"})
    assert res.ok is False and "read-only" in res.error


async def test_registry_times_out_slow_tool():
    slow = Tool("slow", "sleeps", {"type": "object", "properties": {}}, lambda: time.sleep(1))
    reg = ToolRegistry([slow], timeout_s=0.05)
    res = await reg.call("slow", {})
    assert res.ok is False and "timed out" in res.error


async def test_registry_hides_unexpected_exception_details():
    def boom():
        raise RuntimeError("secret internal detail")

    reg = ToolRegistry([Tool("boom", "fails", {"type": "object", "properties": {}}, boom)], timeout_s=1)
    res = await reg.call("boom", {})
    assert res.error == "tool 'boom' failed: RuntimeError"


def test_specs_are_openai_function_format(registry):
    names = [s["function"]["name"] for s in registry.specs()]
    assert names == ["sql_query", "search_logs", "lookup_runbook"]
    assert all(s["type"] == "function" and s["function"]["parameters"]["type"] == "object" for s in registry.specs())
