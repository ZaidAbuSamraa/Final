"""Read models for the dashboard: campaign list and detail, versions, usage metrics."""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .checks import blocking, texts
from .models import Asset, AuditLog, Brand, Campaign, ContentItem, ItemVersion, ModelCall, PipelineEvent
from .platforms import render_caption


def iso(value) -> str | None:
    return value.isoformat() if value else None


def brand_view(b: Brand) -> dict[str, Any]:
    return {"id": b.id, "name": b.name, "name_ar": b.name_ar, "description": b.description, "voice": b.voice,
            "dos": b.dos, "donts": b.donts, "banned_terms": b.banned_terms, "required_hashtags": b.required_hashtags,
            "colors": b.colors, "is_synthetic": b.is_synthetic}


def rendered(kind: str, language: str, platform: str | None, body: dict[str, Any]) -> dict[str, str]:
    """Text exactly as it would be pasted, per language."""
    if kind == "caption" and platform:
        return {language: render_caption(platform, body)}
    if kind == "plan_day":
        return {lang: render_caption(body["platform"], body[lang] | {"body": body[lang]["caption"]})
                for lang in ("ar", "en") if body.get(lang)}
    return {language: "\n".join(t for _, _, t in texts(kind, language, body))}


def version_view(v: ItemVersion, item: ContentItem) -> dict[str, Any]:
    return {"version": v.version, "body": v.body, "source": v.source, "author": v.author, "instruction": v.instruction,
            "issues": v.issues, "scores": v.scores, "created_at": iso(v.created_at),
            "rendered": rendered(item.kind, item.language, item.platform, v.body)}


def item_view(i: ContentItem) -> dict[str, Any]:
    return {"id": i.id, "key": i.key, "kind": i.kind, "language": i.language, "platform": i.platform,
            "status": i.status, "review_note": i.review_note, "human_checklist": i.human_checklist,
            "reviewed_by": i.reviewed_by, "reviewed_at": iso(i.reviewed_at), "current_version": i.current_version,
            "versions": [version_view(v, i) for v in reversed(i.versions)]}


def asset_view(a: Asset) -> dict[str, Any]:
    details = {k: v for k, v in a.details.items() if k != "background_file"}
    return {"id": a.id, "campaign_id": a.campaign_id, "kind": a.kind, "status": a.status, "approval": a.approval,
            "media_type": a.media_type, "width": a.width, "height": a.height, "size_bytes": a.size_bytes,
            "sha256": a.sha256, "ai_generated": a.ai_generated, "details": details, "attributes": a.attributes,
            "error": a.error, "reviewed_by": a.reviewed_by, "created_at": iso(a.created_at)}


def usage(calls: list[ModelCall]) -> dict[str, Any]:
    costs = [c.estimated_cost_usd for c in calls]
    waits = sum(1 for c in calls if not c.ok and "rate limited" in (c.error or ""))
    return {"calls": len(calls), "failed": sum(not c.ok for c in calls) - waits, "rate_limit_waits": waits,
            "input_tokens": sum(c.input_tokens for c in calls), "output_tokens": sum(c.output_tokens for c in calls),
            "latency_ms": sum(c.latency_ms for c in calls),
            "estimated_cost_usd": round(sum(c or 0 for c in costs), 6), "cost_complete": all(c is not None for c in costs)}


def campaign_summary(c: Campaign) -> dict[str, Any]:
    states = Counter(i.status for i in c.items)
    return {"id": c.id, "title": c.title, "status": c.status, "stage": c.stage, "error": c.error,
            "brand": {"id": c.brand.id, "name": c.brand.name, "name_ar": c.brand.name_ar, "colors": c.brand.colors},
            "product_name": c.brief["product_name"], "language": c.brief["language"], "platforms": c.brief["platforms"],
            "items": {"total": len(c.items), "approved": states["approved"], "pending": states["pending"],
                      "rejected": states["rejected"],
                      "blocked": sum(1 for i in c.items if i.status == "pending" and blocking(i.current.issues))},
            "cover_asset_id": next((a.id for a in reversed(c.assets) if a.kind != "reference" and a.status == "ready"), None),
            "created_at": iso(c.created_at), "updated_at": iso(c.updated_at), "approved_by": c.approved_by}


def list_campaigns(s: Session, *, status: str | None, brand_id: str | None, q: str | None, limit: int, offset: int) -> dict:
    query = select(Campaign)
    if status:
        query = query.where(Campaign.status == status)
    if brand_id:
        query = query.where(Campaign.brand_id == brand_id)
    if q:
        like = f"%{q}%"
        query = query.where(or_(Campaign.title.ilike(like), Campaign.brief["product_name"].as_string().ilike(like)))
    total = s.scalar(select(func.count()).select_from(query.subquery()))
    rows = s.scalars(query.order_by(Campaign.created_at.desc()).limit(limit).offset(offset))
    return {"total": total, "items": [campaign_summary(c) for c in rows]}


def campaign_detail(s: Session, c: Campaign) -> dict[str, Any]:
    calls = list(s.scalars(select(ModelCall).where(ModelCall.campaign_id == c.id).order_by(ModelCall.id)))
    events = s.scalars(select(PipelineEvent).where(PipelineEvent.campaign_id == c.id).order_by(PipelineEvent.id))
    entity_ids = [c.id, *(i.id for i in c.items), *(a.id for a in c.assets)]
    audit = s.scalars(select(AuditLog).where(AuditLog.entity_id.in_(entity_ids)).order_by(AuditLog.id.desc()))
    return {
        **campaign_summary(c), "brief": c.brief, "analysis": c.analysis, "brand": brand_view(c.brand),
        "approved_at": iso(c.approved_at), "items_detail": [item_view(i) for i in c.items],
        "assets": [asset_view(a) for a in c.assets], "usage": usage(calls),
        "events": [{"id": e.id, "stage": e.stage, "status": e.status, "message": e.message, "details": e.details,
                    "duration_ms": e.duration_ms, "created_at": iso(e.created_at)} for e in events],
        "model_calls": [{"id": m.id, "purpose": m.purpose, "provider": m.provider, "model": m.model,
                         "prompt": f"{m.prompt_name}@{m.prompt_version}#{m.prompt_hash}", "ok": m.ok, "error": m.error,
                         "latency_ms": m.latency_ms, "input_tokens": m.input_tokens, "output_tokens": m.output_tokens,
                         "estimated_cost_usd": m.estimated_cost_usd, "created_at": iso(m.created_at)} for m in calls],
        "audit": [{"id": a.id, "actor": a.actor, "action": a.action, "details": a.details, "created_at": iso(a.created_at)}
                  for a in audit],
    }


def metrics(s: Session) -> dict[str, Any]:
    items = list(s.scalars(select(ContentItem)))
    first = [next(v for v in i.versions if v.version == 1) for i in items]
    calls = list(s.scalars(select(ModelCall)))
    by_purpose: dict[tuple[str, str], list[ModelCall]] = defaultdict(list)
    for m in calls:
        by_purpose[(m.purpose, m.model)].append(m)
    scores: dict[str, list[int]] = defaultdict(list)
    for i in items:
        for k, v in (i.current.scores or {}).items():
            scores[k].append(v)
    assets = Counter((a.kind, a.status) for a in s.scalars(select(Asset)))
    n = len(items) or 1
    return {
        "campaigns": dict(Counter(s.scalars(select(Campaign.status)))),
        "items": {"total": len(items), **{k: sum(i.status == k for i in items) for k in ("approved", "pending", "rejected")}},
        "quality": {
            "first_draft_clean_rate": round(sum(not blocking(v.issues) for v in first) / n, 3) if items else None,
            "current_clean_rate": round(sum(not blocking(i.current.issues) for i in items) / n, 3) if items else None,
            "average_scores": {k: round(sum(v) / len(v), 2) for k, v in scores.items()},
            "top_issues": Counter(x["code"] for v in first for x in v.issues).most_common(8),
        },
        "versions": dict(Counter(s.scalars(select(ItemVersion.source)))),
        "assets": [{"kind": k, "status": st, "count": c} for (k, st), c in sorted(assets.items())],
        "usage": usage(calls),
        "usage_by_purpose": [{"purpose": p, "model": m, **usage(v)} for (p, m), v in sorted(by_purpose.items())],
    }
