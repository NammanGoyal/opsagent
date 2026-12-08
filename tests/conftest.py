from __future__ import annotations

import pytest

from opsagent.config import Settings
from opsagent.db import ensure_db
from opsagent.tools import build_registry


@pytest.fixture
def settings(tmp_path) -> Settings:
    s = Settings(db_path=tmp_path / "incidents.db", tool_timeout_s=2.0)
    ensure_db(s.db_path)
    return s


@pytest.fixture
def registry(settings):
    return build_registry(settings)
