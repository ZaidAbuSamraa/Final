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
    webhook_secret: str = ""  # when set, inbound webhooks must carry a valid HMAC-SHA256 signature
    webhook_tolerance_s: int = 300  # max age of a signed webhook (replay protection)
    cors_origins: str = "http://localhost:3001"
    rate_limit_per_minute: int = 60  # per client IP, for webhooks and the test inbox
    allow_fault_injection: bool = True  # demo switch to simulate failed steps; forced off in production
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'data' / 'app.db').as_posix()}"
    business_name: str = "Sahel Tech"  # synthetic business used for the demo knowledge base

    # --- LLM ---
    llm_provider: str = "openai_compatible"  # anthropic | openai_compatible | mock
    llm_model: str = "openai/gpt-oss-120b"
    llm_effort: str = "low"
    llm_timeout_s: float = 60.0
    llm_max_retries: int = 2
    anthropic_api_key: str = ""
    anthropic_enable_fallbacks: bool = True
    openai_compat_base_url: str = "https://api.groq.com/openai/v1"
    openai_compat_api_key: str = ""

    # --- Workflow policy ---
    min_classification_confidence: float = 0.6  # below this a human triages the message
    min_knowledge_score: float = 0.35  # below this the knowledge base "does not cover" the question
    step_max_attempts: int = 3  # bounded retries per workflow step (first try included)
    step_retry_backoff_s: float = 0.5
    step_timeout_s: float = 90.0
    max_concurrent_workflows: int = 2  # bursts queue up instead of overrunning free-tier LLM rate limits
    sla_minutes_high: int = 60
    sla_minutes_medium: int = 8 * 60
    sla_minutes_low: int = 24 * 60
    lead_follow_up_hours: float = 24.0
    scheduler_interval_s: float = 30.0  # reminder / SLA checks
    conversation_reuse_days: int = 7  # a new message from the same contact joins the open conversation

    # --- Channels ---
    outbound_mode: str = "sandbox"  # sandbox: nothing leaves the system | live: real send where a channel is configured
    telegram_bot_token: str = ""
    telegram_polling: bool = False  # long-poll getUpdates (works without a public URL)
    telegram_webhook_secret: str = ""  # for webhook mode: Telegram's X-Telegram-Bot-Api-Secret-Token
    telegram_api_base: str = "https://api.telegram.org"

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def fault_injection_enabled(self) -> bool:
        return self.allow_fault_injection and not self.is_production

    def sla_minutes(self, priority: str) -> int:
        return {"high": self.sla_minutes_high, "medium": self.sla_minutes_medium}.get(priority, self.sla_minutes_low)


@lru_cache
def get_settings() -> Settings:
    return Settings()
