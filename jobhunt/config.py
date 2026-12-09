"""Settings (.env) and the YAML config files (search + applicant profile)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

load_dotenv()  # so OPENAI_API_KEY in .env reaches the Agents SDK


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="JOBHUNT_", extra="ignore")

    database_url: str = "postgresql+psycopg://jobhunt:jobhunt@localhost:5432/jobhunt"
    openai_model: str | None = None
    # Optional OpenAI-compatible provider instead of OpenAI (see jobhunt/llm/provider.py)
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_max_retries: int = 6
    resume_path: Path = Path("data/resume.pdf")
    profile_path: Path = Path("config/profile.yaml")
    search_path: Path = Path("config/search.yaml")
    reports_dir: Path = Path("reports")
    browser_profile_dir: Path = Path(".browser-profile")
    score_concurrency: int = 4
    # Max LLM requests per minute (0 = no limit). Gemini's free tier allows 15; 12 leaves headroom.
    llm_rpm: int = 0
    # How often to wait and retry a job that hit a per-minute rate limit (HTTP 429).
    llm_rate_limit_retries: int = 4


class Filters(BaseModel):
    # Role types to keep: thesis, phd, working_student, internship, graduate_trainee, entry_level, other.
    job_types: list[str] = Field(default_factory=list)
    # Country presets expanded to country + city names (see jobhunt/geo.py). Combined with `locations` (OR).
    countries: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    # Field/topic words; a job must mention at least one in its title or description.
    keywords: list[str] = Field(default_factory=list)
    title_include: list[str] = Field(default_factory=list)
    title_exclude: list[str] = Field(default_factory=list)
    description_exclude: list[str] = Field(default_factory=list)

    @field_validator("job_types")
    @classmethod
    def _known_types(cls, v: list[str]) -> list[str]:
        from .classify import JOB_TYPES

        bad = [t for t in v if t not in JOB_TYPES]
        if bad:
            raise ValueError(f"Unknown job_types {bad}; use any of {JOB_TYPES}")
        return v

    @field_validator("countries")
    @classmethod
    def _known_countries(cls, v: list[str]) -> list[str]:
        from .geo import COUNTRY_TERMS

        bad = [c for c in v if c.lower() not in COUNTRY_TERMS]
        if bad:
            raise ValueError(f"Unknown countries {bad}; supported: {sorted(COUNTRY_TERMS)} (or list places in `locations`)")
        return [c.lower() for c in v]


class SearchConfig(BaseModel):
    min_score: int = 70
    max_age_days: int = 21
    max_scores_per_run: int = 150
    filters: Filters = Field(default_factory=Filters)
    sources: list[dict[str, Any]] = Field(default_factory=list)


def load_search(path: Path) -> SearchConfig:
    if not path.exists():
        raise FileNotFoundError(f"Search config not found: {path}")
    return SearchConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


def load_profile(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(
            f"Applicant profile not found: {path}. Copy config/profile.example.yaml to {path} and fill it in."
        )
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


settings = Settings()
