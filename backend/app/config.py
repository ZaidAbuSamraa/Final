"""Application settings, loaded from environment variables / .env (never hard-coded secrets)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(BACKEND_DIR.parent / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- App / security ---
    app_env: str = "development"  # development | test | production
    app_api_key: str = ""  # when set, every /api request must send X-API-Key (the dashboard proxy adds it)
    cors_origins: str = "http://localhost:3002"
    rate_limit_per_minute: int = 30  # per client IP, for requests that start model calls or uploads
    allow_fault_injection: bool = True  # demo switch to simulate failed model calls; forced off in production
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'data' / 'app.db').as_posix()}"
    media_dir: Path = BACKEND_DIR / "data" / "media"

    # --- Text models. LLM_MODEL analyses the brief and writes English; ARABIC_MODEL writes Arabic and the bilingual
    # plan. Each one reviews what the other wrote, so no model grades its own text. ---
    llm_provider: str = "openai_compatible"  # anthropic | openai_compatible | mock
    llm_model: str = "openai/gpt-oss-120b"
    arabic_model: str = "qwen/qwen3.8-27b"  # empty = use LLM_MODEL (the review is then no longer independent)
    llm_effort: str = "low"
    llm_timeout_s: float = 90.0
    llm_max_retries: int = 2
    anthropic_api_key: str = ""
    anthropic_enable_fallbacks: bool = True
    openai_compat_base_url: str = "https://api.groq.com/openai/v1"
    openai_compat_api_key: str = ""

    # --- Multimodal model (reads reference images) ---
    vision_model: str = "qwen/qwen3.8-27b"  # must accept images; same provider and key as LLM_*

    # --- Image generation ---
    image_provider: str = "pollinations"  # pollinations (no key) | openai_compatible | none
    image_base_url: str = "https://image.pollinations.ai"
    image_model: str = ""  # empty = provider default
    image_api_key: str = ""
    image_timeout_s: float = 90.0

    # --- Pipeline policy ---
    stage_max_attempts: int = 3  # attempts per model call (first try included)
    max_rate_limit_waits: int = 6  # "try again in N seconds" answers are waited for and do not use up an attempt
    retry_backoff_s: float = 1.0
    max_rate_limit_wait_s: float = 75.0  # longest Retry-After we wait for; longer (daily quota) fails the stage
    max_revision_rounds: int = 2
    max_concurrent_campaigns: int = 1  # one campaign at a time fits free-tier token limits
    min_review_score: int = 3  # an AI review score below this (1-5) triggers a revision

    # --- Uploads ---
    max_upload_mb: int = 5
    max_reference_images: int = 3

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def fault_injection_enabled(self) -> bool:
        return self.allow_fault_injection and not self.is_production


@lru_cache
def get_settings() -> Settings:
    return Settings()
