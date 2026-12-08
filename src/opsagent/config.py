"""Runtime settings, read once from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PACKAGE_DATA = Path(__file__).parent / "data"


@dataclass(frozen=True)
class Settings:
    db_path: Path = Path("var/incidents.db")
    log_dir: Path = PACKAGE_DATA / "logs"
    runbook_dir: Path = PACKAGE_DATA / "runbooks"
    # "offline" (deterministic, no network) or "openai" (any OpenAI-compatible /chat/completions endpoint).
    llm_provider: str = "offline"
    openai_base_url: str = "http://localhost:11434/v1"
    openai_api_key: str = ""
    openai_model: str = "llama3.1"
    llm_timeout_s: float = 30.0
    # Guardrails.
    max_steps: int = 5
    tool_timeout_s: float = 5.0
    request_timeout_s: float = 60.0
    sql_row_limit: int = 50

    @classmethod
    def from_env(cls) -> Settings:
        env = os.environ.get
        d = cls()
        return cls(
            db_path=Path(env("OPSAGENT_DB_PATH", str(d.db_path))),
            log_dir=Path(env("OPSAGENT_LOG_DIR", str(d.log_dir))),
            runbook_dir=Path(env("OPSAGENT_RUNBOOK_DIR", str(d.runbook_dir))),
            llm_provider=env("OPSAGENT_LLM_PROVIDER", d.llm_provider),
            openai_base_url=env("OPENAI_BASE_URL", d.openai_base_url),
            openai_api_key=env("OPENAI_API_KEY", d.openai_api_key),
            openai_model=env("OPENAI_MODEL", d.openai_model),
            llm_timeout_s=float(env("OPSAGENT_LLM_TIMEOUT_S", d.llm_timeout_s)),
            max_steps=int(env("OPSAGENT_MAX_STEPS", d.max_steps)),
            tool_timeout_s=float(env("OPSAGENT_TOOL_TIMEOUT_S", d.tool_timeout_s)),
            request_timeout_s=float(env("OPSAGENT_REQUEST_TIMEOUT_S", d.request_timeout_s)),
            sql_row_limit=int(env("OPSAGENT_SQL_ROW_LIMIT", d.sql_row_limit)),
        )
