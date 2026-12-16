"""Application settings: one place, overridable via ``.env`` / environment."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_NULLABLE_FIELDS = (
    "history_file", "geckodriver_path", "firefox_binary",
    "proxy", "user_agent", "log_file", "debug_dir", "profile_dir",
)


class Settings(BaseSettings):
    """All tunables. Environment variables use the ``TRACKER_`` prefix."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="TRACKER_",
        extra="ignore",
    )

    # What to scrape
    marketplace: str = "foxtrot"
    input_file: Path = Path("articles.txt")

    # Output
    output_file: Path = Path("reports/prices_report.xlsx")
    history_file: Path | None = Path("reports/prices_history.csv")
    report_language: Literal["ru", "en", "uk"] = "ru"

    # Browser
    headless: bool = True
    geckodriver_path: Path | None = None  # None -> Selenium Manager
    firefox_binary: Path | None = None
    proxy: str | None = None
    user_agent: str | None = None  # None -> real Firefox UA
    locale: str = "uk-UA"
    disable_cache: bool = True
    tracking_protection: bool = True
    # Optional: keep cookies between runs, so a security check you passed by hand is remembered
    profile_dir: Path | None = None

    # Timeouts and resilience
    page_load_timeout: float = Field(30, gt=0)
    element_timeout: float = Field(15, gt=0)
    data_timeout: float = Field(5, ge=0)
    max_retries: int = Field(3, ge=1)
    retry_backoff: float = Field(2.0, ge=0)
    min_pause: float = Field(4.0, ge=0)
    max_pause: float = Field(8.0, ge=0)
    abort_after_blocks: int = Field(3, ge=1)
    # Visible browser only: seconds to wait for YOU to pass a security check by hand
    challenge_wait: float = Field(120, ge=0)
    driver_start_attempts: int = Field(2, ge=1)

    # Logging
    log_level: str = "INFO"
    log_file: Path | None = None
    # On a parse failure the page HTML is saved here, so selectors can be fixed from real data
    debug_dir: Path | None = Path("reports/debug")
    # Save the HTML of EVERY fetched page to debug_dir (to find selectors for a new site)
    save_html: bool = False

    @field_validator(*_NULLABLE_FIELDS, mode="before")
    @classmethod
    def _empty_to_none(cls, value):
        """``TRACKER_PROXY=`` in .env must mean "not set", not an empty string."""
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("log_level")
    @classmethod
    def _normalize_level(cls, value: str) -> str:
        value = value.upper()
        if value not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError(f"unknown log level: {value}")
        return value

    @model_validator(mode="after")
    def _check_pauses(self) -> "Settings":
        if self.min_pause > self.max_pause:
            raise ValueError("min_pause must be <= max_pause")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Lazy, cached settings (no work is done at import time)."""
    return Settings()
