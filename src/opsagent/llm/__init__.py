"""LLM providers behind one small protocol."""

from __future__ import annotations

from opsagent.config import Settings
from opsagent.llm.base import LLMError, LLMProvider, LLMResponse, Message, ToolCall
from opsagent.llm.offline import OfflineProvider
from opsagent.llm.openai_compat import OpenAICompatProvider

__all__ = [
    "LLMError",
    "LLMProvider",
    "LLMResponse",
    "Message",
    "OfflineProvider",
    "OpenAICompatProvider",
    "ToolCall",
    "make_provider",
]


def make_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "offline":
        return OfflineProvider()
    if settings.llm_provider == "openai":
        return OpenAICompatProvider(
            base_url=settings.openai_base_url,
            model=settings.openai_model,
            api_key=settings.openai_api_key,
            timeout_s=settings.llm_timeout_s,
        )
    raise ValueError(f"unknown LLM provider {settings.llm_provider!r}; use 'offline' or 'openai'")
