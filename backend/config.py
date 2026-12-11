"""Centralised configuration (single source of truth).

Values come from environment variables or the `.env` file at the project root.
Nothing else in the codebase should read os.environ directly.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent

LLMProvider = Literal["gemini", "groq", "openai", "ollama"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # ---- LLM -------------------------------------------------------------
    llm_provider: LLMProvider = "gemini"
    llm_model: str | None = None  # None -> provider default (see backend/agents/llm.py)
    # Comma-separated fallback models tried in order if the primary fails (503/504/timeout).
    # None -> provider default chain; "" -> no fallbacks.
    llm_fallback_models: str | None = None
    llm_temperature: float = 0.1
    llm_timeout_seconds: int = 30
    llm_max_retries: int = 0  # SDK-level retries; our fallback chain handles transient errors

    google_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    ollama_base_url: str = "http://localhost:11434"

    # ---- Agent limits ----------------------------------------------------
    max_agent_iterations: int = 6
    max_plan_steps: int = 6
    # The demo teacher's subject: used when a request names no subject or exam (stated in the answer).
    default_subject: str = "Physics"
    tool_timeout_seconds: int = 30

    # ---- Storage ----------------------------------------------------------
    data_dir: Path = PROJECT_ROOT / "data"
    database_url: str | None = None  # default: sqlite file in data_dir

    # ---- Uploads ----------------------------------------------------------
    max_upload_mb: int = 15

    # ---- Server -----------------------------------------------------------
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    @property
    def sqlite_path(self) -> Path:
        return self.data_dir / "school.db"

    @property
    def resolved_database_url(self) -> str:
        return self.database_url or f"sqlite:///{self.sqlite_path.as_posix()}"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"

    @property
    def index_dir(self) -> Path:
        return self.data_dir / "index"

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.uploads_dir, self.exports_dir, self.index_dir):
            d.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings
