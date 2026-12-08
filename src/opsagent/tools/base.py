"""Tool registry: schemas, argument validation and timeout-bounded execution."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


class ToolError(Exception):
    """An expected tool failure (bad input, guardrail rejection). Its message is shown to the model."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema for the arguments object
    fn: Callable[..., Any]

    def spec(self) -> dict[str, Any]:
        """OpenAI-style function-tool spec."""
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    data: Any = None
    error: str | None = None

    def to_json(self) -> str:
        return json.dumps({"ok": self.ok, "data": self.data, "error": self.error}, default=str)


_JSON_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
}


def validate_arguments(tool: Tool, args: dict[str, Any]) -> None:
    """Minimal JSON-schema check: required keys, no unknown keys, primitive types, enums."""
    if not isinstance(args, dict):
        raise ToolError("arguments must be a JSON object")
    props: dict[str, Any] = tool.parameters.get("properties", {})
    unknown = sorted(set(args) - set(props))
    if unknown:
        raise ToolError(f"unexpected argument(s): {', '.join(unknown)}")
    missing = [k for k in tool.parameters.get("required", []) if k not in args]
    if missing:
        raise ToolError(f"missing required argument(s): {', '.join(missing)}")
    for key, value in args.items():
        schema = props[key]
        if value is None and not _is_required(tool, key):
            continue
        expected = _JSON_TYPES.get(schema.get("type", ""))
        # bool is a subclass of int; don't accept True as an integer.
        if expected and (not isinstance(value, expected) or (isinstance(value, bool) and bool not in expected)):
            raise ToolError(f"argument '{key}' must be of type {schema['type']}")
        if "enum" in schema and value not in schema["enum"]:
            raise ToolError(f"argument '{key}' must be one of {schema['enum']}")


def _is_required(tool: Tool, key: str) -> bool:
    return key in tool.parameters.get("required", [])


class ToolRegistry:
    def __init__(self, tools: list[Tool], *, timeout_s: float) -> None:
        self._tools = {t.name: t for t in tools}
        self.timeout_s = timeout_s

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def get(self, name: str) -> Tool:
        return self._tools[name]

    @property
    def names(self) -> list[str]:
        return list(self._tools)

    def specs(self) -> list[dict[str, Any]]:
        return [t.spec() for t in self._tools.values()]

    async def call(self, name: str, args: dict[str, Any]) -> ToolResult:
        """Run a tool. Never raises: failures come back as ToolResult(ok=False) so the model can react."""
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(False, error=f"unknown tool '{name}'; available: {', '.join(self._tools)}")
        try:
            validate_arguments(tool, args)
            # Tools are blocking (sqlite, file IO) so they run in a worker thread. wait_for bounds how long
            # the agent waits; the SQL tool also aborts its own query at the deadline (see tools/sql.py).
            data = await asyncio.wait_for(asyncio.to_thread(tool.fn, **args), timeout=self.timeout_s)
        except ToolError as exc:
            return ToolResult(False, error=str(exc))
        except TimeoutError:
            return ToolResult(False, error=f"tool '{name}' timed out after {self.timeout_s:g}s")
        except Exception as exc:  # unexpected bug in a tool: report type only, keep the agent alive
            return ToolResult(False, error=f"tool '{name}' failed: {type(exc).__name__}")
        return ToolResult(True, data=data)
