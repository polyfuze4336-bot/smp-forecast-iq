# ─────────────────────────────────────────────────────────────────────────────
# config.py — Settings & environment configuration
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

_PROJECT_ROOT = Path(__file__).parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "SMP Forecast IQ API"
    app_version: str = "1.0.0"

    # Demo mode — uses local model bundles when True (no AML calls required)
    demo_mode: bool = True

    # Azure ML managed online endpoint (optional)
    azureml_endpoint_url: str = ""
    azureml_endpoint_key: str = ""

    # Azure OpenAI — explanation engine
    # Auth priority: Managed Identity > API key
    azure_openai_endpoint: str = ""
    azure_openai_deployment: str = "gpt-4o"
    azure_openai_api_version: str = "2024-02-01"
    azure_openai_api_key: str = ""  # fallback only; prefer Managed Identity

    # Local artifact / data paths (auto-resolved relative to project root when empty)
    artifacts_dir: str = ""
    data_status_path: str = ""

    # CORS — comma-separated string or list
    cors_origins: List[str] = ["http://localhost:3000", "http://localhost:3001"]

    def get_artifacts_dir(self) -> Path:
        return Path(self.artifacts_dir) if self.artifacts_dir else _PROJECT_ROOT / "ml" / "artifacts"

    def get_data_status_path(self) -> Path:
        return (
            Path(self.data_status_path)
            if self.data_status_path
            else _PROJECT_ROOT / "data" / "data_status.json"
        )


@lru_cache
def get_settings() -> Settings:
    """Return cached settings singleton."""
    return Settings()
