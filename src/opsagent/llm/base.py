"""Provider-neutral chat types and the LLMProvider protocol."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant", "tool"]
    content: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)  # assistant only
    tool_call_id: str | None = None  # tool only
    name: str | None = None  # tool only


@dataclass(frozen=True)
class LLMResponse:
    content: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)


class LLMError(RuntimeError):
    """The provider could not produce a response (network, HTTP status, malformed body)."""


class LLMProvider(Protocol):
    name: str

    async def complete(self, messages: list[Message], tools: list[dict[str, Any]]) -> LLMResponse: ...

    async def aclose(self) -> None: ...
