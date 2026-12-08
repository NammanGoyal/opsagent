"""The agent loop: ask the model, run the tools it requests, feed results back, repeat until it answers.

Guardrails: at most `max_steps` model turns, a per-tool timeout (in the registry), and a wall-clock budget
for the whole request. Tool failures are returned to the model as data, never raised.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from opsagent.llm.base import LLMError, LLMProvider, Message
from opsagent.tools.base import ToolRegistry

SYSTEM_PROMPT = (
    "You are an SRE support assistant. Answer questions about incidents, service logs and runbooks "
    "using the provided tools. Use sql_query for anything about incidents or services (read-only SELECT), "
    "search_logs for log evidence, and lookup_runbook for remediation steps. Base every claim on tool "
    "output; if the tools cannot answer, say so. Keep answers short."
)

StopReason = Literal["answered", "max_steps", "timeout", "llm_error"]


@dataclass
class ToolCallTrace:
    step: int
    name: str
    arguments: dict[str, Any]
    ok: bool
    error: str | None
    duration_ms: float


@dataclass
class AgentResult:
    answer: str
    stopped_reason: StopReason
    steps: int
    tool_calls: list[ToolCallTrace] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class Agent:
    def __init__(
        self, provider: LLMProvider, registry: ToolRegistry, *, max_steps: int = 5, timeout_s: float = 60.0
    ) -> None:
        if max_steps < 1:
            raise ValueError("max_steps must be >= 1")
        self.provider = provider
        self.registry = registry
        self.max_steps = max_steps
        self.timeout_s = timeout_s

    async def run(self, question: str) -> AgentResult:
        trace: list[ToolCallTrace] = []
        progress = {"steps": 0}
        try:
            async with asyncio.timeout(self.timeout_s):
                return await self._loop(question, trace, progress)
        except TimeoutError:
            return AgentResult(
                f"Stopped: the request exceeded its {self.timeout_s:g}s time budget.",
                "timeout", progress["steps"], trace,
            )
        except LLMError as exc:
            return AgentResult(f"Stopped: the language model failed ({exc}).", "llm_error", progress["steps"], trace)

    async def _loop(self, question: str, trace: list[ToolCallTrace], progress: dict[str, int]) -> AgentResult:
        messages = [Message("system", SYSTEM_PROMPT), Message("user", question)]
        specs = self.registry.specs()
        for step in range(1, self.max_steps + 1):
            progress["steps"] = step
            response = await self.provider.complete(messages, specs)
            if not response.tool_calls:
                return AgentResult(response.content or "", "answered", step, trace)
            messages.append(Message("assistant", response.content, tool_calls=response.tool_calls))
            for call in response.tool_calls:
                start = time.perf_counter()
                result = await self.registry.call(call.name, call.arguments)
                trace.append(ToolCallTrace(
                    step, call.name, call.arguments, result.ok, result.error,
                    round((time.perf_counter() - start) * 1000, 2),
                ))
                messages.append(Message("tool", result.to_json(), tool_call_id=call.id, name=call.name))
        return AgentResult(
            f"Stopped after {self.max_steps} steps without a final answer.", "max_steps", self.max_steps, trace
        )
