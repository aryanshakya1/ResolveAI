"""Centralized configuration for ResolveAI backend and sandbox paths."""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


WORKSPACE_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=str(WORKSPACE_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_provider: str = "openai"
    openai_api_key: str = ""
    gemini_api_key: str = ""
    model_fast: str = "gpt-4o-mini"
    model_reasoning: str = "gpt-4o"
    model_fallback: str = "gpt-4o-mini"

    resolveai_secret_key: str = "dev-only-change-me-in-production-32bytes"

    platform_db_path: str = "backend/resolveai.db"
    sandbox_dir: str = "sandbox_app"
    sandbox_db_path: str = "sandbox_app/collectops.db"

    agent_max_steps: int = 10
    agent_max_fix_attempts: int = 2
    agent_max_tokens_per_turn: int = 32000
    scheduler_poll_interval_seconds: int = 15
    sandbox_command_timeout_seconds: int = 15

    @property
    def resolved_platform_db_path(self) -> Path:
        p = Path(self.platform_db_path)
        return p if p.is_absolute() else (WORKSPACE_ROOT / p).resolve()

    @property
    def resolved_sandbox_dir(self) -> Path:
        p = Path(self.sandbox_dir)
        return p if p.is_absolute() else (WORKSPACE_ROOT / p).resolve()

    @property
    def resolved_sandbox_db_path(self) -> Path:
        p = Path(self.sandbox_db_path)
        return p if p.is_absolute() else (WORKSPACE_ROOT / p).resolve()


settings = Settings()
