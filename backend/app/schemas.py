"""Pydantic models: API payloads, normalized inbound messages and validated AI outputs."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CHANNELS = ("web_form", "email", "whatsapp", "telegram")
CATEGORIES = ("sales_lead", "product_inquiry", "complaint", "support_request", "other")
INTENTS = (
    "pricing", "availability", "bulk_order", "product_question", "order_status", "delivery_issue",
    "refund_request", "return_exchange", "warranty_claim", "technical_issue", "account_access",
    "payment_issue", "feedback", "partnership", "other",
)
SENTIMENTS = ("positive", "neutral", "negative")
URGENCIES = ("low", "medium", "high")
LANGUAGES = ("ar", "en", "mixed")
SENSITIVE_REASONS = (
    "legal_threat", "personal_or_payment_data", "account_security", "safety_hazard", "abusive_language",
    "media_or_regulator", "data_deletion_request", "large_refund_or_compensation",
)
LEAD_STATUSES = ("new", "contacted", "qualified", "proposal", "won", "lost")
FAILURE_POINTS = ("llm", "knowledge", "crm", "send")

Channel = Literal["web_form", "email", "whatsapp", "telegram"]


# --------------------------------------------------------------------------- #
# Inbound
# --------------------------------------------------------------------------- #
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


class Sender(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, max_length=120)
    email: str | None = Field(None, max_length=200)
    phone: str | None = Field(None, max_length=40)
    telegram_chat_id: str | None = Field(None, max_length=40)
    company: str | None = Field(None, max_length=120)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip().lower()
        if not _EMAIL.fullmatch(v):
            raise ValueError("invalid email address")
        return v

    @model_validator(mode="after")
    def _reachable(self) -> "Sender":
        if not (self.email or self.phone or self.telegram_chat_id):
            raise ValueError("sender needs an email, phone or telegram_chat_id")
        return self


class InboundMessage(BaseModel):
    """Channel-independent message produced by every channel adapter."""
    model_config = ConfigDict(extra="forbid")

    channel: Channel
    idempotency_key: str = Field(..., min_length=1, max_length=200)
    external_id: str | None = Field(None, max_length=120)
    sender: Sender
    subject: str | None = Field(None, max_length=200)
    text: str = Field(..., min_length=1, max_length=4000)

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        v = v.replace("\x00", "").strip()
        if not v:
            raise ValueError("message text is empty")
        return v


class GenericWebhook(BaseModel):
    """Documented generic webhook body (web forms, chat widgets, any integration)."""
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(..., min_length=1, max_length=120, pattern=r"^[A-Za-z0-9._:@<>+=/-]+$")
    channel: Channel = "web_form"
    sender: Sender
    subject: str | None = Field(None, max_length=200)
    text: str = Field(..., min_length=1, max_length=4000)


class TestInboxMessage(BaseModel):
    """Body of POST /api/test-inbox: lets the dashboard inject a message as if it came from a channel."""
    model_config = ConfigDict(extra="forbid")

    channel: Channel = "web_form"
    event_id: str | None = Field(None, max_length=120, pattern=r"^[A-Za-z0-9._:@<>+=/-]+$")  # reuse one to demonstrate a duplicate delivery
    sender: Sender
    subject: str | None = Field(None, max_length=200)
    text: str = Field(..., min_length=1, max_length=4000)
    simulate_failure: Literal["llm", "knowledge", "crm", "send"] | None = None


class IngestResult(BaseModel):
    duplicate: bool
    message_id: str | None
    conversation_id: str | None
    run_id: str | None
    webhook_event_id: str
    duplicate_count: int = 0


# --------------------------------------------------------------------------- #
# AI outputs (validated before use)
# --------------------------------------------------------------------------- #
class Entities(BaseModel):
    model_config = ConfigDict(extra="ignore")

    products: list[str] = Field(default_factory=list, max_length=8)
    order_id: str | None = Field(None, max_length=40)
    quantity: int | None = Field(None, ge=0, le=1_000_000)
    company: str | None = Field(None, max_length=120)
    budget: str | None = Field(None, max_length=80)


class ClassificationOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    language: Literal["ar", "en", "mixed"]
    category: Literal["sales_lead", "product_inquiry", "complaint", "support_request", "other"]
    intent: Literal[
        "pricing", "availability", "bulk_order", "product_question", "order_status", "delivery_issue",
        "refund_request", "return_exchange", "warranty_claim", "technical_issue", "account_access",
        "payment_issue", "feedback", "partnership", "other",
    ]
    sentiment: Literal["positive", "neutral", "negative"]
    urgency: Literal["low", "medium", "high"]
    confidence: float = Field(..., ge=0, le=1)
    is_sensitive: bool = False
    sensitive_reasons: list[str] = Field(default_factory=list, max_length=8)
    entities: Entities = Field(default_factory=Entities)
    search_queries: list[str] = Field(default_factory=list, max_length=5)
    summary: str = Field("", max_length=400)

    @field_validator("sensitive_reasons")
    @classmethod
    def _reasons(cls, v: list[str]) -> list[str]:
        return [r for r in v if r in SENSITIVE_REASONS]

    @field_validator("search_queries")
    @classmethod
    def _queries(cls, v: list[str]) -> list[str]:
        return [q.strip()[:80] for q in v if q and q.strip()]


class DraftOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reply: str = Field(..., min_length=10, max_length=1500)
    cited_article_ids: list[str] = Field(default_factory=list, max_length=5)
    needs_human: bool = False
    needs_human_reason: str | None = Field(None, max_length=300)


# --------------------------------------------------------------------------- #
# Dashboard actions
# --------------------------------------------------------------------------- #
class Reviewer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer: str = Field(..., min_length=2, max_length=80)


class ApproveRequest(Reviewer):
    body: str | None = Field(None, min_length=5, max_length=2000)  # edited text, if the reviewer changed it
    note: str | None = Field(None, max_length=500)


class RejectRequest(Reviewer):
    note: str = Field(..., min_length=3, max_length=500)


class HumanDraftRequest(Reviewer):
    body: str = Field(..., min_length=5, max_length=2000)


class LeadUpdate(Reviewer):
    status: Literal["new", "contacted", "qualified", "proposal", "won", "lost"] | None = None
    assigned_to: str | None = Field(None, max_length=32)
    note: str | None = Field(None, max_length=300)


class ReminderCreate(Reviewer):
    due_in_minutes: int = Field(..., ge=1, le=60 * 24 * 60)
    note: str = Field("", max_length=300)


class ReminderAction(Reviewer):
    action: Literal["done", "snooze", "cancel"]
    snooze_minutes: int = Field(60 * 24, ge=1, le=60 * 24 * 30)


class AssignRequest(Reviewer):
    assigned_to: str = Field(..., max_length=32)


class AuditEntry(BaseModel):
    actor: str
    action: str
    entity_type: str
    entity_id: str
    details: dict[str, Any]
    created_at: datetime
