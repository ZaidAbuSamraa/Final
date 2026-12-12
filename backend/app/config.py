"""Application settings, loaded from environment variables / .env (never hard-coded secrets)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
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
    app_api_key: str = ""  # when set, every /api request must send X-API-Key
    cors_origins: str = "http://localhost:3000"
    rate_limit_per_minute: int = 30
    allow_fault_injection: bool = True  # lets demos simulate failed tools; forced off in production
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'data' / 'app.db').as_posix()}"

    # --- LLM ---
    llm_provider: str = "anthropic"  # anthropic | openai_compatible | mock
    llm_model: str = "claude-opus-5"
    llm_effort: str = "low"  # Anthropic effort: low | medium | high (extraction/planning are simple tasks)
    llm_timeout_s: float = 60.0
    llm_max_retries: int = 2
    anthropic_api_key: str = ""
    anthropic_enable_fallbacks: bool = True
    openai_compat_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    openai_compat_api_key: str = ""

    # --- Agent limits ---
    agent_max_steps: int = 8
    agent_max_replans: int = 2
    tool_timeout_s: float = 8.0
    tool_max_retries: int = 2
    tool_retry_backoff_s: float = 0.5
    max_results_per_tool: int = 20

    # --- Data sources ---
    external_api_base_url: str = "https://dummyjson.com"
    fx_api_base_url: str = "https://api.frankfurter.dev/v1"
    public_api_base_url: str = "http://localhost:8000"  # used to build catalog source URLs
    default_currency: str = "USD"
    stale_after_days: int = 30

    # --- Ranking weights (must sum to 1.0, shown in the UI) ---
    w_budget_fit: float = Field(0.25)
    w_spec_match: float = Field(0.20)
    w_relevance: float = Field(0.20)
    w_availability: float = Field(0.15)
    w_rating: float = Field(0.08)
    w_value: float = Field(0.08)
    w_freshness: float = Field(0.04)

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def fault_injection_enabled(self) -> bool:
        return self.allow_fault_injection and not self.is_production

    @property
    def ranking_weights(self) -> dict[str, float]:
        return {
            "budget_fit": self.w_budget_fit,
            "spec_match": self.w_spec_match,
            "relevance": self.w_relevance,
            "availability": self.w_availability,
            "rating": self.w_rating,
            "value": self.w_value,
            "freshness": self.w_freshness,
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()
