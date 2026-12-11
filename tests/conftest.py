"""Test configuration: every test session gets its own freshly seeded database.

DATA_DIR is set *before* any backend module reads settings, and the hub forwards it
to MCP server subprocesses, so tests never touch the developer's data/ folder.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="edupilot-test-"))
os.environ["DATA_DIR"] = str(_TMP)
os.environ.pop("DATABASE_URL", None)
os.environ["LLM_PROVIDER"] = os.environ.get("TEST_LLM_PROVIDER", "ollama")


@pytest.fixture(scope="session", autouse=True)
def seeded_db() -> Path:
    from backend.db.seed import reset_database, seed

    reset_database()
    seed()
    return _TMP


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
