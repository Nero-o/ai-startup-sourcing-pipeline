"""Settings loaded from environment variables (and `.env`) via pydantic-settings."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from startup_sourcing.models import Theme

ScorerName = Literal["kev", "llm", "mock"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_ignore_empty=True,  # an empty CI variable means "use the default"
    )

    # Extract
    opencorporates_api_token: str | None = None
    rapidapi_key: str | None = None
    rapidapi_host: str | None = None
    search_theme: Theme = "space"
    max_company_age_years: int = Field(default=6, ge=1)
    max_pages: int = Field(default=2, ge=1)

    # Transform
    fuzzy_threshold: float = Field(default=80, ge=0, le=100)

    # Enrich
    website_enrichment: bool = True
    scorer: ScorerName = "mock"
    anthropic_api_key: str | None = None
    llm_model: str = "claude-opus-5-5"
    kev_base_url: str = "http://127.0.0.1:8009"
    kev_api_key: str | None = None

    # Load
    google_service_account_file: Path = Path("./service_account.json")
    google_sheet_id: str | None = None
    google_worksheet: str = "Startups"

    # Misc
    data_dir: Path = Path("./data")
    log_level: str = "INFO"
