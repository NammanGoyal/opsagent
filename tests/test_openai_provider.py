from __future__ import annotations

import json

import httpx
import pytest

from opsagent.llm import LLMError, Message, OpenAICompatProvider, ToolCall

TOOLS = [{"type": "function", "function": {"name": "sql_query", "description": "d", "parameters": {"type": "object"}}}]


def _provider(handler) -> OpenAICompatProvider:
    client = httpx.AsyncClient(base_url="http://llm.test/v1", transport=httpx.MockTransport(handler))
    return OpenAICompatProvider(base_url="unused", model="test-model", client=client)


async def test_sends_openai_payload_and_parses_tool_calls():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": "c1", "type": "function",
                            "function": {"name": "sql_query", "arguments": "{\"query\": \"SELECT 1\"}"}}],
        }}]})

    history = [
        Message("user", "q"),
        Message("assistant", None, tool_calls=[ToolCall("c0", "search_logs", {"query": "x"})]),
        Message("tool", '{"ok": true}', tool_call_id="c0", name="search_logs"),
    ]
    resp = await _provider(handler).complete(history, TOOLS)

    assert seen["url"] == "http://llm.test/v1/chat/completions"
    body = seen["body"]
    assert body["model"] == "test-model" and body["tools"] == TOOLS and body["temperature"] == 0
    assert body["messages"][1]["tool_calls"][0]["function"] == {"name": "search_logs", "arguments": '{"query": "x"}'}
    assert body["messages"][2] == {"role": "tool", "content": '{"ok": true}', "tool_call_id": "c0"}
    assert resp.tool_calls == [ToolCall("c1", "sql_query", {"query": "SELECT 1"})]


async def test_plain_answer_and_bad_json_arguments():
    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": "done", "tool_calls": [
            {"id": "c1", "function": {"name": "sql_query", "arguments": "{not json"}}]}}]})

    resp = await _provider(handler).complete([Message("user", "q")], [])
    assert resp.content == "done"
    # Malformed args are passed through so the registry rejects them and the model sees why.
    assert resp.tool_calls[0].arguments == {"_unparseable_arguments": "{not json"}


@pytest.mark.parametrize(
    ("handler", "match"),
    [
        (lambda r: httpx.Response(500, text="boom"), "HTTP 500"),
        (lambda r: httpx.Response(200, json={"unexpected": True}), "malformed"),
        (lambda r: (_ for _ in ()).throw(httpx.ConnectError("refused")), "request failed"),
    ],
)
async def test_errors_become_llm_error(handler, match):
    with pytest.raises(LLMError, match=match):
        await _provider(handler).complete([Message("user", "q")], [])
