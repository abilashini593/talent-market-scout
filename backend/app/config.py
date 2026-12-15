"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Runtime settings for the Talent Market Scout backend."""

    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gemini_api_key: Optional[str] = None
    gemini_primary_model: str = "gemini-3.5-flash-lite"
    gemini_fallback_model: str = "gemini-3.8-flash"

    adzuna_app_id: Optional[str] = None
    adzuna_app_key: Optional[str] = None
    adzuna_base_url: str = "https://api.adzuna.com/v1/api/jobs"
    frankfurter_base_url: str = "https://api.frankfurter.app/latest"

    frontend_origin: str = "http://localhost:5173"

    # Graph & tool-calling limits
    min_postings_threshold: int = 15
    max_search_retries: int = 2
    max_tool_calls_per_round: int = 4
    max_total_api_calls: int = 10
    batch_size: int = 40
    http_timeout_seconds: float = 15.0


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
