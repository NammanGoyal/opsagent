"""Client for any OpenAI-compatible /chat/completions endpoint (OpenAI, Ollama, vLLM, LM Studio, ...)."""

from __future__ import annotations

import json
from typing import Any

import httpx

from opsagent.llm.base import LLMError, LLMResponse, Message, ToolCall


def to_openai_message(m: Message) -> dict[str, Any]:
    out: dict[str, Any] = {"role": m.role, "content": m.content}
    if m.tool_calls:
        out["tool_calls"] = [
            {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
            for c in m.tool_calls
        ]
    if m.role == "tool":
        out["tool_call_id"] = m.tool_call_id
    return out


def _parse_arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw or "{}")
    except json.JSONDecodeError:
        parsed = None
    # Leave malformed arguments for the registry to reject, so the model sees the error and can retry.
    return parsed if isinstance(parsed, dict) else {"_unparseable_arguments": str(raw)}


class OpenAICompatProvider:
    name = "openai"

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout_s: float = 30.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.model = model
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = client or httpx.AsyncClient(base_url=base_url.rstrip("/"), headers=headers, timeout=timeout_s)

    async def complete(self, messages: list[Message], tools: list[dict[str, Any]]) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [to_openai_message(m) for m in messages],
            "temperature": 0,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        try:
            resp = await self._client.post("/chat/completions", json=payload)
        except httpx.HTTPError as exc:
            raise LLMError(f"LLM request failed: {type(exc).__name__}: {exc}") from exc
        if resp.status_code >= 400:
            raise LLMError(f"LLM returned HTTP {resp.status_code}: {resp.text[:200]}")
        try:
            msg = resp.json()["choices"][0]["message"]
            calls = [
                ToolCall(id=c["id"], name=c["function"]["name"], arguments=_parse_arguments(c["function"].get("arguments")))
                for c in msg.get("tool_calls") or []
            ]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"malformed LLM response: {exc!r}") from exc
        return LLMResponse(content=msg.get("content"), tool_calls=calls)

    async def aclose(self) -> None:
        await self._client.aclose()
