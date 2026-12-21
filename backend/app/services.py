"""Read models for the dashboard API (serialisation + queries + metrics)."""
from __future__ import annotations

import statistics
from collections import Counter
from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .models import (AuditLog, Classification, Conversation, Customer, Draft, KBArticle, Lead, LLMCall, Message,
                     OutboundMessage, Reminder, TeamMember, WebhookEvent, WorkflowEvent, WorkflowRun, utcnow)
from .textutil import mask_contact

PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}


def _iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


def team_map(s: Session) -> dict[str, dict]:
    return {m.id: {"id": m.id, "name": m.name, "role": m.role} for m in s.scalars(select(TeamMember))}


def customer_view(c: Customer) -> dict:
    return {"id": c.id, "name": c.name or "Unknown", "company": c.company, "email": mask_contact(c.email),
            "phone": mask_contact(c.phone), "telegram": mask_contact(c.telegram_chat_id), "synthetic": c.is_synthetic}


def sla_view(conv: Conversation, now: datetime | None = None) -> dict:
    now = now or utcnow()
    due = conv.sla_due_at
    if due is None:
        return {"due_at": None, "breached": False, "responded_at": _iso(conv.first_response_at), "minutes_left": None}
    if conv.first_response_at:
        breached = conv.first_response_at > due
        left = None
    else:
        breached = conv.status == "open" and now > due
        left = int((due - now).total_seconds() // 60)
    return {"due_at": _iso(due), "breached": breached, "responded_at": _iso(conv.first_response_at),
            "minutes_left": left}


def classification_view(c: Classification | None) -> dict | None:
    if c is None:
        return None
    return {"language": c.language, "category": c.category, "intent": c.intent, "sentiment": c.sentiment,
            "urgency": c.urgency, "confidence": c.confidence, "is_sensitive": c.is_sensitive,
            "sensitive_reasons": c.sensitive_reasons, "injection_suspected": c.injection_suspected,
            "entities": c.entities, "search_queries": c.search_queries, "summary": c.summary,
            "generated_by": c.generated_by, "llm_error": c.llm_error}


def draft_view(d: Draft) -> dict:
    return {"id": d.id, "version": d.version, "body": d.body, "language": d.language, "citations": d.citations,
            "generated_by": d.generated_by, "kind": d.kind, "grounding_issues": d.grounding_issues, "status": d.status,
            "created_by": d.created_by, "created_at": _iso(d.created_at), "reviewed_by": d.reviewed_by,
            "reviewed_at": _iso(d.reviewed_at), "review_note": d.review_note}


def run_summary(run: WorkflowRun) -> dict:
    return {"id": run.id, "state": run.state, "route": run.route, "reasons": run.escalation_reasons or [],
            "priority": run.priority, "failed_step": run.failed_step, "error": run.error,
            "attempts": run.attempts or {}, "created_at": _iso(run.created_at), "decided_at": _iso(run.decided_at),
            "reviewed_at": _iso(run.reviewed_at), "sent_at": _iso(run.sent_at),
            "simulate_failure": run.simulate_failure}


def run_detail(s: Session, run: WorkflowRun) -> dict:
    c = s.scalars(select(Classification).where(Classification.message_id == run.message_id)).first()
    drafts = s.scalars(select(Draft).where(Draft.run_id == run.id).order_by(Draft.version)).all()
    events = s.scalars(select(WorkflowEvent).where(WorkflowEvent.run_id == run.id).order_by(WorkflowEvent.id)).all()
    outbound = s.scalars(select(OutboundMessage).where(OutboundMessage.run_id == run.id)).all()
    calls = s.scalars(select(LLMCall).where(LLMCall.run_id == run.id).order_by(LLMCall.id)).all()
    kb = {a.id: a for a in s.scalars(select(KBArticle).where(KBArticle.id.in_([h["id"] for h in run.retrieved or []])))}
    return {
        **run_summary(run), "message_id": run.message_id,
        "classification": classification_view(c),
        "retrieved": [{**h, "url": f"/knowledge#{h['id']}", "body_en": kb[h["id"]].body_en if h["id"] in kb else None,
                       "body_ar": kb[h["id"]].body_ar if h["id"] in kb else None} for h in run.retrieved or []],
        "drafts": [draft_view(d) for d in drafts],
        "events": [{"id": e.id, "step": e.step, "status": e.status, "from_state": e.from_state, "to_state": e.to_state,
                    "attempt": e.attempt, "duration_ms": e.duration_ms, "detail": e.detail,
                    "created_at": _iso(e.created_at)} for e in events],
        "outbound": [{"id": o.id, "channel": o.channel, "recipient": o.recipient, "status": o.status,
                      "sandbox": o.sandbox, "attempts": o.attempts, "error": o.error, "approved_by": o.approved_by,
                      "provider_message_id": o.provider_message_id, "sent_at": _iso(o.sent_at)} for o in outbound],
        "llm_calls": [{"purpose": k.purpose, "model": k.model, "prompt": f"{k.prompt_name}@{k.prompt_version}#{k.prompt_hash}",
                       "ok": k.ok, "error": k.error, "latency_ms": k.latency_ms, "input_tokens": k.input_tokens,
                       "output_tokens": k.output_tokens, "estimated_cost_usd": k.estimated_cost_usd} for k in calls],
    }


def conversation_summary(s: Session, conv: Conversation, team: dict[str, dict]) -> dict:
    last = s.scalars(select(Message).where(Message.conversation_id == conv.id)
                     .order_by(Message.created_at.desc()).limit(1)).first()
    count = s.scalar(select(func.count()).select_from(Message).where(Message.conversation_id == conv.id))
    run = s.scalars(select(WorkflowRun).where(WorkflowRun.conversation_id == conv.id)
                    .order_by(WorkflowRun.created_at.desc()).limit(1)).first()
    c = s.scalars(select(Classification).where(Classification.message_id == run.message_id)).first() if run else None
    return {
        "id": conv.id, "channel": conv.channel, "subject": conv.subject, "status": conv.status,
        "priority": conv.priority, "category": conv.category, "assigned_to": team.get(conv.assigned_to),
        "customer": customer_view(conv.customer), "message_count": count,
        "last_message": {"direction": last.direction, "body": last.body[:160], "at": _iso(last.created_at)}
        if last else None,
        "latest_run": run_summary(run) if run else None,
        "classification": classification_view(c), "sla": sla_view(conv),
        "created_at": _iso(conv.created_at), "last_message_at": _iso(conv.last_message_at),
    }


def list_conversations(s: Session, *, status: str | None, category: str | None, channel: str | None,
                       priority: str | None, state: str | None, q: str | None, limit: int, offset: int) -> dict:
    stmt = select(Conversation)
    if status:
        stmt = stmt.where(Conversation.status == status)
    if category:
        stmt = stmt.where(Conversation.category == category)
    if channel:
        stmt = stmt.where(Conversation.channel == channel)
    if priority:
        stmt = stmt.where(Conversation.priority == priority)
    if state:
        stmt = stmt.where(Conversation.id.in_(select(WorkflowRun.conversation_id).where(WorkflowRun.state == state)))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Conversation.id.in_(select(Message.conversation_id).where(Message.body.ilike(like))),
                              Conversation.customer_id.in_(select(Customer.id).where(Customer.name.ilike(like)))))
    total = s.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = s.scalars(stmt.order_by(Conversation.last_message_at.desc()).limit(limit).offset(offset)).all()
    team = team_map(s)
    return {"total": total, "items": [conversation_summary(s, c, team) for c in rows]}


def lead_view(lead: Lead, team: dict[str, dict]) -> dict:
    return {"id": lead.id, "status": lead.status, "interest": lead.interest, "quantity": lead.quantity,
            "score": lead.score, "assigned_to": team.get(lead.assigned_to), "customer": customer_view(lead.customer),
            "conversation_id": lead.conversation_id, "created_at": _iso(lead.created_at),
            "updated_at": _iso(lead.updated_at),
            "reminders": [reminder_view(r) for r in lead.reminders]}


def reminder_view(r: Reminder) -> dict:
    now = utcnow()
    return {"id": r.id, "lead_id": r.lead_id, "due_at": _iso(r.due_at), "status": r.status, "note": r.note,
            "overdue": r.status in ("pending", "due") and r.due_at < now, "notified_at": _iso(r.notified_at),
            "completed_at": _iso(r.completed_at), "completed_by": r.completed_by}


def conversation_detail(s: Session, conv: Conversation) -> dict:
    team = team_map(s)
    runs = s.scalars(select(WorkflowRun).where(WorkflowRun.conversation_id == conv.id)
                     .order_by(WorkflowRun.created_at)).all()
    lead = s.scalars(select(Lead).where(Lead.conversation_id == conv.id)).first() or s.scalars(
        select(Lead).where(Lead.customer_id == conv.customer_id).order_by(Lead.created_at.desc())).first()
    ids = [conv.id, *[r.id for r in runs], *[r.message_id for r in runs]]
    ids += [d for (d,) in s.execute(select(Draft.id).where(Draft.run_id.in_([r.id for r in runs])))]
    if lead:
        ids += [lead.id, *[r.id for r in lead.reminders]]
    run_ids = [r.id for r in runs]
    audit_rows = s.scalars(select(AuditLog).where(or_(
        AuditLog.entity_id.in_(ids), func.json_extract(AuditLog.details, "$.run_id").in_(run_ids),
        func.json_extract(AuditLog.details, "$.lead_id").in_([lead.id] if lead else []))).order_by(AuditLog.id)).all()
    return {
        **conversation_summary(s, conv, team),
        "messages": [{"id": m.id, "direction": m.direction, "channel": m.channel, "subject": m.subject, "body": m.body,
                      "sandbox": m.sandbox, "created_at": _iso(m.created_at)} for m in conv.messages],
        "runs": [run_detail(s, r) for r in runs],
        "lead": lead_view(lead, team) if lead else None,
        "audit": [{"actor": a.actor, "action": a.action, "entity_type": a.entity_type, "entity_id": a.entity_id,
                   "details": a.details, "created_at": _iso(a.created_at)} for a in audit_rows],
    }


def approvals(s: Session) -> list[dict]:
    team = team_map(s)
    runs = s.scalars(select(WorkflowRun).where(WorkflowRun.state.in_(("awaiting_approval", "escalated")))).all()
    out = []
    for run in runs:
        conv = s.get(Conversation, run.conversation_id)
        msg = s.get(Message, run.message_id)
        draft = s.scalars(select(Draft).where(Draft.run_id == run.id, Draft.status == "pending")
                          .order_by(Draft.version.desc())).first()
        c = s.scalars(select(Classification).where(Classification.message_id == run.message_id)).first()
        out.append({"run": run_summary(run), "conversation_id": conv.id, "channel": conv.channel,
                    "customer": customer_view(conv.customer), "assigned_to": team.get(conv.assigned_to),
                    "message": {"body": msg.body, "created_at": _iso(msg.created_at)},
                    "classification": classification_view(c), "draft": draft_view(draft) if draft else None,
                    "sla": sla_view(conv)})
    out.sort(key=lambda x: (PRIORITY_ORDER.get(x["run"]["priority"], 3), x["run"]["created_at"]))
    return out


def list_runs(s: Session, state: str | None, limit: int) -> list[dict]:
    stmt = select(WorkflowRun)
    if state:
        stmt = stmt.where(WorkflowRun.state == state)
    runs = s.scalars(stmt.order_by(WorkflowRun.created_at.desc()).limit(limit)).all()
    out = []
    for run in runs:
        msg = s.get(Message, run.message_id)
        c = s.scalars(select(Classification).where(Classification.message_id == run.message_id)).first()
        last_event = s.scalars(select(WorkflowEvent).where(WorkflowEvent.run_id == run.id)
                               .order_by(WorkflowEvent.id.desc()).limit(1)).first()
        retries = s.scalar(select(func.count()).select_from(WorkflowEvent)
                           .where(WorkflowEvent.run_id == run.id, WorkflowEvent.status == "retry"))
        out.append({**run_summary(run), "conversation_id": run.conversation_id, "channel": msg.channel,
                    "message_preview": msg.body[:100], "category": c.category if c else None,
                    "classified_by": c.generated_by if c else None, "retries": retries,
                    "last_event": {"step": last_event.step, "status": last_event.status,
                                   "at": _iso(last_event.created_at)} if last_event else None})
    return out


def _avg_minutes(pairs: list[tuple[datetime | None, datetime | None]]) -> float | None:
    vals = [(b - a).total_seconds() / 60 for a, b in pairs if a and b]
    return round(statistics.mean(vals), 2) if vals else None


def metrics(s: Session) -> dict[str, Any]:
    runs = s.scalars(select(WorkflowRun)).all()
    classes = s.scalars(select(Classification)).all()
    drafts = s.scalars(select(Draft)).all()
    convs = s.scalars(select(Conversation)).all()
    leads = s.scalars(select(Lead)).all()
    msgs = {m.id: m for m in s.scalars(select(Message).where(Message.direction == "inbound"))}
    reviewed = [d for d in drafts if d.status in ("approved", "rejected") and d.reviewed_by]
    approved_as_is = sum(1 for d in drafts if d.status == "approved" and d.generated_by != "human")
    edited = sum(1 for d in drafts if d.status == "approved" and d.generated_by == "human")
    rejected = sum(1 for d in drafts if d.status == "rejected" and d.reviewed_by)
    decided = [r for r in runs if r.route]
    reasons = Counter(reason.split(":")[0] if reason.startswith("sensitive") else reason
                      for r in runs for reason in (r.escalation_reasons or []))
    calls = s.scalars(select(LLMCall)).all()
    by_purpose: dict[str, dict] = {}
    for k in calls:
        p = by_purpose.setdefault(k.purpose, {"calls": 0, "ok": 0, "input_tokens": 0, "output_tokens": 0,
                                              "latency": [], "cost": 0.0, "cost_known": True})
        p["calls"] += 1
        p["ok"] += int(k.ok)
        p["input_tokens"] += k.input_tokens
        p["output_tokens"] += k.output_tokens
        p["latency"].append(k.latency_ms)
        if k.estimated_cost_usd is None:
            p["cost_known"] = False
        else:
            p["cost"] += k.estimated_cost_usd
    dup = s.scalar(select(func.coalesce(func.sum(WebhookEvent.duplicate_count), 0)))
    return {
        "messages": len(msgs), "conversations": len(convs),
        "open_conversations": sum(1 for c in convs if c.status == "open"),
        "by_category": dict(Counter(c.category for c in classes)),
        "by_language": dict(Counter(c.language for c in classes)),
        "by_state": dict(Counter(r.state for r in runs)),
        "classified_by": dict(Counter(c.generated_by for c in classes)),
        "routes": dict(Counter(r.route for r in decided)),
        "escalation_rate": round(sum(1 for r in decided if r.route == "escalated") / len(decided), 3) if decided else None,
        "escalation_reasons": dict(reasons.most_common()),
        "review": {"approved_as_is": approved_as_is, "approved_after_edit": edited, "rejected": rejected,
                   "reviewed": len(reviewed)},
        "duplicates_ignored": int(dup or 0),
        "failed_runs": sum(1 for r in runs if r.state == "failed"),
        "avg_minutes_to_draft": _avg_minutes([(r.created_at, r.decided_at) for r in runs]),
        "avg_minutes_to_reply": _avg_minutes([(msgs[r.message_id].created_at if r.message_id in msgs else None,
                                               r.sent_at) for r in runs]),
        "sla": {"breached": sum(1 for c in convs if sla_view(c)["breached"]),
                "with_sla": sum(1 for c in convs if c.sla_due_at)},
        "leads": dict(Counter(lead.status for lead in leads)),
        "reminders_due": s.scalar(select(func.count()).select_from(Reminder).where(Reminder.status == "due")),
        "llm": {k: {"calls": v["calls"], "success_rate": round(v["ok"] / v["calls"], 3),
                    "input_tokens": v["input_tokens"], "output_tokens": v["output_tokens"],
                    "avg_latency_ms": round(statistics.mean(v["latency"])),
                    "estimated_cost_usd": round(v["cost"], 5) if v["cost_known"] else None}
                for k, v in by_purpose.items()},
    }


def webhook_events(s: Session, limit: int) -> list[dict]:
    rows = s.scalars(select(WebhookEvent).order_by(WebhookEvent.received_at.desc()).limit(limit)).all()
    return [{"id": e.id, "channel": e.channel, "idempotency_key": e.idempotency_key, "source": e.source,
             "signature_checked": e.signature_checked, "message_id": e.message_id,
             "duplicate_count": e.duplicate_count, "last_duplicate_at": _iso(e.last_duplicate_at),
             "received_at": _iso(e.received_at)} for e in rows]
