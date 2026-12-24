"""Database tables. Content is versioned: an item never changes in place, a new version is added.

Only synthetic brands are seeded. Uploaded reference images are re-encoded (EXIF/GPS removed) and stored with the
uploader's statement of the rights they hold.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """Stores naive UTC (SQLite has no time zones) and always returns timezone-aware UTC."""
    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None and value.tzinfo is not None:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        return value

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=timezone.utc) if value is not None else None


def new_id() -> str:
    return uuid.uuid4().hex[:16]


class Brand(Base):
    """Brand knowledge base: the rules every campaign of the brand must follow."""
    __tablename__ = "brands"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    name_ar: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(Text, default="")
    voice: Mapped[str] = mapped_column(Text, default="")
    dos: Mapped[list[str]] = mapped_column(JSON, default=list)
    donts: Mapped[list[str]] = mapped_column(JSON, default=list)
    banned_terms: Mapped[list[str]] = mapped_column(JSON, default=list)
    required_hashtags: Mapped[list[str]] = mapped_column(JSON, default=list)
    colors: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)  # primary, accent, background, text
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Campaign(Base):
    __tablename__ = "campaigns"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    brand_id: Mapped[str] = mapped_column(ForeignKey("brands.id"), index=True)
    title: Mapped[str] = mapped_column(String(160))
    brief: Mapped[dict[str, Any]] = mapped_column(JSON)  # validated CampaignBrief
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    # Pipeline position: the next stage to run. A failed campaign resumes from here.
    stage: Mapped[str] = mapped_column(String(20), default="vision")
    error: Mapped[str | None] = mapped_column(Text, default=None)
    simulate_failure: Mapped[str | None] = mapped_column(String(20), default=None)
    analysis: Mapped[dict[str, Any] | None] = mapped_column(JSON, default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    approved_by: Mapped[str | None] = mapped_column(String(80), default=None)

    brand: Mapped[Brand] = relationship(lazy="joined")
    items: Mapped[list[ContentItem]] = relationship(back_populates="campaign", order_by="ContentItem.position")
    assets: Mapped[list[Asset]] = relationship(back_populates="campaign", order_by="Asset.created_at")


class ContentItem(Base):
    """One editable piece of content (e.g. the Arabic Instagram caption, or day 3 of the plan)."""
    __tablename__ = "content_items"
    __table_args__ = (UniqueConstraint("campaign_id", "key"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"), index=True)
    key: Mapped[str] = mapped_column(String(60))  # stable name, e.g. caption.ar.instagram
    kind: Mapped[str] = mapped_column(String(20))  # headlines | description | ctas | caption | plan_day
    language: Mapped[str] = mapped_column(String(5))  # ar | en | both
    platform: Mapped[str | None] = mapped_column(String(20), default=None)
    position: Mapped[int] = mapped_column(Integer, default=0)
    current_version: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | approved | rejected
    review_note: Mapped[str | None] = mapped_column(Text, default=None)
    human_checklist: Mapped[dict[str, bool] | None] = mapped_column(JSON, default=None)
    reviewed_by: Mapped[str | None] = mapped_column(String(80), default=None)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)

    campaign: Mapped[Campaign] = relationship(back_populates="items")
    versions: Mapped[list[ItemVersion]] = relationship(back_populates="item", order_by="ItemVersion.version")

    @property
    def current(self) -> ItemVersion:
        return next(v for v in self.versions if v.version == self.current_version)


class ItemVersion(Base):
    __tablename__ = "item_versions"
    __table_args__ = (UniqueConstraint("item_id", "version"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    item_id: Mapped[str] = mapped_column(ForeignKey("content_items.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    body: Mapped[dict[str, Any]] = mapped_column(JSON)
    source: Mapped[str] = mapped_column(String(20))  # generated | revised | regenerated | edited | restored
    author: Mapped[str] = mapped_column(String(80))  # model name, or the person who edited
    instruction: Mapped[str | None] = mapped_column(Text, default=None)  # what the revision was asked to change
    issues: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)  # automatic + AI review findings
    scores: Mapped[dict[str, int] | None] = mapped_column(JSON, default=None)  # AI review, 1-5
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    item: Mapped[ContentItem] = relationship(back_populates="versions")


class Asset(Base):
    """Image + metadata. kind: reference (uploaded) | generated (image model) | creative (composed ad)."""
    __tablename__ = "assets"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    campaign_id: Mapped[str | None] = mapped_column(ForeignKey("campaigns.id"), index=True, default=None)
    kind: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="ready")  # generating | ready | failed
    approval: Mapped[str] = mapped_column(String(20), default="pending")  # pending | approved | rejected
    filename: Mapped[str | None] = mapped_column(String(80), default=None)
    media_type: Mapped[str | None] = mapped_column(String(40), default=None)
    width: Mapped[int | None] = mapped_column(Integer, default=None)
    height: Mapped[int | None] = mapped_column(Integer, default=None)
    size_bytes: Mapped[int | None] = mapped_column(Integer, default=None)
    sha256: Mapped[str | None] = mapped_column(String(64), default=None)
    ai_generated: Mapped[bool] = mapped_column(Boolean, default=False)
    # rights basis (reference) or model, prompt, seed, source asset (generated/creative)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    attributes: Mapped[dict[str, Any] | None] = mapped_column(JSON, default=None)  # vision model output
    error: Mapped[str | None] = mapped_column(Text, default=None)
    reviewed_by: Mapped[str | None] = mapped_column(String(80), default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    campaign: Mapped[Campaign | None] = relationship(back_populates="assets")


class PipelineEvent(Base):
    __tablename__ = "pipeline_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id"), index=True)
    stage: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))  # started | completed | skipped | failed | warning
    message: Mapped[str] = mapped_column(Text, default="")
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    duration_ms: Mapped[int | None] = mapped_column(Integer, default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ModelCall(Base):
    __tablename__ = "model_calls"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    campaign_id: Mapped[str | None] = mapped_column(ForeignKey("campaigns.id"), index=True, default=None)
    purpose: Mapped[str] = mapped_column(String(40))
    provider: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(80))
    prompt_name: Mapped[str] = mapped_column(String(40))
    prompt_version: Mapped[str] = mapped_column(String(20))
    prompt_hash: Mapped[str] = mapped_column(String(20))
    ok: Mapped[bool] = mapped_column(Boolean)
    error: Mapped[str | None] = mapped_column(Text, default=None)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    estimated_cost_usd: Mapped[float | None] = mapped_column(Float, default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(60))
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(32), index=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
