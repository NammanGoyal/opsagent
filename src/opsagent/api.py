"""FastAPI service. Run with: uvicorn opsagent.api:create_app --factory"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from opsagent.agent import Agent
from opsagent.config import Settings
from opsagent.db import ensure_db
from opsagent.llm import LLMProvider, make_provider
from opsagent.tools import build_registry


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class ToolCallRequest(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict)


def create_app(settings: Settings | None = None, provider: LLMProvider | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    ensure_db(settings.db_path)
    registry = build_registry(settings)
    provider = provider or make_provider(settings)
    agent = Agent(provider, registry, max_steps=settings.max_steps, timeout_s=settings.request_timeout_s)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await provider.aclose()

    app = FastAPI(title="opsagent", version="0.1.0", lifespan=lifespan)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {"status": "ok", "provider": provider.name, "tools": registry.names}

    @app.get("/tools")
    async def list_tools() -> list[dict[str, Any]]:
        return registry.specs()

    @app.post("/tools/{name}")
    async def call_tool(name: str, body: ToolCallRequest) -> dict[str, Any]:
        """Call one tool directly, bypassing the model. Useful for debugging."""
        if name not in registry:
            raise HTTPException(404, f"unknown tool '{name}'")
        result = await registry.call(name, body.arguments)
        if not result.ok:
            raise HTTPException(400, result.error)
        return {"data": result.data}

    @app.post("/ask")
    async def ask(body: AskRequest) -> dict[str, Any]:
        return (await agent.run(body.question)).to_dict()

    return app
