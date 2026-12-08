from __future__ import annotations

import asyncio

from opsagent.agent import Agent
from opsagent.llm import LLMError, LLMResponse, OfflineProvider, ToolCall
from opsagent.llm.offline import plan_steps


class ScriptedProvider:
    """Returns canned responses in order and records the messages it was shown."""

    name = "scripted"

    def __init__(self, responses):
        self.responses = list(responses)
        self.seen = []

    async def complete(self, messages, tools):
        self.seen.append(list(messages))
        return self.responses.pop(0)

    async def aclose(self):
        pass


async def test_loop_runs_tool_and_feeds_result_back(registry):
    provider = ScriptedProvider([
        LLMResponse(None, [ToolCall("c1", "sql_query", {"query": "SELECT COUNT(*) FROM incidents"})]),
        LLMResponse("There are 18 incidents."),
    ])
    result = await Agent(provider, registry).run("how many incidents?")
    assert result.stopped_reason == "answered" and result.steps == 2
    assert result.answer == "There are 18 incidents."
    tool_msg = provider.seen[1][-1]
    assert tool_msg.role == "tool" and tool_msg.tool_call_id == "c1" and '"rows": [[18]]' in tool_msg.content


async def test_guardrail_rejection_is_reported_to_model_not_raised(registry):
    provider = ScriptedProvider([
        LLMResponse(None, [ToolCall("c1", "sql_query", {"query": "DELETE FROM incidents"})]),
        LLMResponse("I can't modify data."),
    ])
    result = await Agent(provider, registry).run("delete everything")
    assert result.tool_calls[0].ok is False and "read-only" in result.tool_calls[0].error
    assert '"ok": false' in provider.seen[1][-1].content


async def test_max_steps_stops_a_looping_model(registry):
    class Looping(ScriptedProvider):
        async def complete(self, messages, tools):
            return LLMResponse(None, [ToolCall("c", "search_logs", {"query": "x"})])

    result = await Agent(Looping([]), registry, max_steps=3).run("loop forever")
    assert result.stopped_reason == "max_steps" and result.steps == 3 and len(result.tool_calls) == 3


async def test_request_timeout(registry):
    class Slow(ScriptedProvider):
        async def complete(self, messages, tools):
            await asyncio.sleep(5)

    result = await Agent(Slow([]), registry, timeout_s=0.05).run("q")
    assert result.stopped_reason == "timeout" and "time budget" in result.answer


async def test_llm_error_is_reported(registry):
    class Broken(ScriptedProvider):
        async def complete(self, messages, tools):
            raise LLMError("HTTP 503")

    result = await Agent(Broken([]), registry).run("q")
    assert result.stopped_reason == "llm_error" and "HTTP 503" in result.answer


# --- offline provider end to end ------------------------------------------------------------------------------

async def test_offline_chains_sql_root_cause_into_runbook(registry):
    agent = Agent(OfflineProvider(), registry)
    result = await agent.run("What was the root cause of the latest SEV1 incident, and which runbook should we follow?")
    assert [c.name for c in result.tool_calls] == ["sql_query", "lookup_runbook"]
    assert result.tool_calls[1].arguments == {"topic": "database connection pool exhausted"}
    assert "Payment API 5xx errors" in result.answer and "Database connection pool exhaustion" in result.answer
    assert result.steps == 3


async def test_offline_chains_logs_into_runbook(registry):
    result = await Agent(OfflineProvider(), registry).run("Any errors in the checkout logs? How do we fix it?")
    assert [c.name for c in result.tool_calls] == ["search_logs", "lookup_runbook"]
    assert result.tool_calls[0].arguments == {"query": "", "service": "checkout", "level": "ERROR"}
    assert "Disk full on a host" in result.answer


async def test_offline_out_of_scope_uses_no_tools(registry):
    result = await Agent(OfflineProvider(), registry).run("What's the weather in Delhi?")
    assert result.tool_calls == [] and result.stopped_reason == "answered" and "only help" in result.answer


def test_offline_sql_filters_use_whitelisted_values_only():
    # A service name not in the whitelist never reaches the SQL text.
    step = plan_steps("how many incidents for payments' OR 1=1 --")[0]
    assert step.args([]) == {"query": "SELECT COUNT(*) AS n FROM incidents WHERE service = 'payments'"}
    step = plan_steps("how many incidents for billing")[0]
    assert step.args([]) == {"query": "SELECT COUNT(*) AS n FROM incidents"}


def test_offline_status_word_mitigated_does_not_trigger_runbook():
    # Regression: the runbook intent used to match the substring "mitigat" inside "mitigated".
    assert [s.tool for s in plan_steps("List mitigated incidents")] == ["sql_query"]
    assert [s.tool for s in plan_steps("How do we mitigate a disk full alert?")] == ["lookup_runbook"]
