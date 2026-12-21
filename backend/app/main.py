"""FastAPI application: webhooks, test inbox, approval workflow, CRM and dashboard API.

Interactive API docs: http://localhost:8000/docs (OpenAPI JSON at /openapi.json).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any, Literal

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import db as dbm
from .audit import audit
from .channels import PARSERS, IgnoredPayload, PayloadError
from .channels.telegram_poll import poll_forever
from .config import get_settings
from .ingest import ingest
from .knowledge import get_index
from .llm import build_provider
from .models import Conversation, KBArticle, Lead, Reminder, TeamMember, WorkflowRun, utcnow
from .prompts import prompt_versions
from .scheduler import run_due_reminders, scheduler_loop
from .schemas import (CATEGORIES, CHANNELS, FAILURE_POINTS, INTENTS, LEAD_STATUSES, ApproveRequest, AssignRequest,
                      HumanDraftRequest, IngestResult, InboundMessage, LeadUpdate, RejectRequest, ReminderAction,
                      ReminderCreate, Reviewer, TestInboxMessage)
from .security import inbound_rate_limit, redact, require_api_key, verify_webhook
from .seed import DATA_DIR, seed
from .services import (approvals, conversation_detail, lead_view, list_conversations, list_runs, metrics,
                       reminder_view, team_map, webhook_events)
from .workflow.engine import ActionError, WorkflowEngine, resume_pending
from .workflow.policy import POLICY_DOC

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines contain request URLs (Telegram token)
log = logging.getLogger("support_automation")


@asynccontextmanager
async def lifespan(app: FastAPI):
    dbm.init_db()
    seeded = seed()
    s = get_settings()
    provider = build_provider(s)
    engine = WorkflowEngine(s, provider)
    app.state.engine = engine
    app.state.tasks = set()
    log.info("startup env=%s llm=%s/%s configured=%s auth=%s webhook_signing=%s outbound=%s seeded=%s",
             s.app_env, s.llm_provider, s.llm_model, provider.configured, bool(s.app_api_key), bool(s.webhook_secret),
             s.outbound_mode, seeded)
    stop = asyncio.Event()
    background = [asyncio.create_task(scheduler_loop(s.scheduler_interval_s, stop))]
    if s.telegram_bot_token and s.telegram_polling:
        background.append(asyncio.create_task(poll_forever(s, lambda rid: spawn(app, engine.process(rid)), stop)))
        log.info("telegram long polling enabled")
    pending = resume_pending(engine)  # crash recovery: finish workflows interrupted by a restart
    for run_id in pending:
        spawn(app, _resume(engine, run_id))
    if pending:
        log.info("resuming %d interrupted workflow(s)", len(pending))
    yield
    stop.set()
    for t in background:
        t.cancel()


async def _resume(engine: WorkflowEngine, run_id: str) -> None:
    await engine.process(run_id)
    await engine.send_approved(run_id)


def spawn(app: FastAPI, coro) -> None:
    task = asyncio.create_task(coro)
    app.state.tasks.add(task)
    task.add_done_callback(app.state.tasks.discard)


app = FastAPI(
    title="GRIDS Customer Support & Sales Automation API",
    version="1.0.0",
    description="Inbound webhooks → AI classification → knowledge retrieval → grounded draft → human approval → "
                "send, with CRM leads, follow-up reminders and a full audit trail (Arabic & English).",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().cors_origins.split(",") if o.strip()],
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["Content-Type", "X-API-Key"],
)


@app.middleware("http")
async def access_log(request: Request, call_next):
    request_id = uuid.uuid4().hex[:8]
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("rid=%s unhandled error on %s %s", request_id, request.method, request.url.path)
        return JSONResponse({"detail": "internal server error", "request_id": request_id}, status_code=500)
    response.headers["X-Request-ID"] = request_id
    log.info("rid=%s %s %s -> %s %dms", request_id, request.method, request.url.path, response.status_code,
             (time.perf_counter() - started) * 1000)
    return response


def get_db():
    yield from dbm.get_db()


def engine_of(request: Request) -> WorkflowEngine:
    return request.app.state.engine


# --------------------------------------------------------------------------- #
# Inbound: webhooks (signed) and the dashboard test inbox
# --------------------------------------------------------------------------- #
def _accept(msg: InboundMessage, request: Request, background: BackgroundTasks, *, source: str, digest: str,
            signature_checked: bool, simulate: str | None = None) -> IngestResult:
    result = ingest(msg, get_settings(), source=source, payload_sha256=digest, signature_checked=signature_checked,
                    simulate_failure=simulate)
    if result.duplicate:
        log.info("duplicate delivery ignored key=%s count=%d", redact(msg.idempotency_key, 60), result.duplicate_count)
    elif result.run_id:
        background.add_task(engine_of(request).process, result.run_id)
        log.info("message accepted channel=%s run=%s text=%s", msg.channel, result.run_id, redact(msg.text, 60))
    return result


@app.post("/webhooks/{channel}", status_code=202, tags=["inbound"], dependencies=[Depends(inbound_rate_limit)],
          responses={200: {"description": "ignored (no customer text)"}, 401: {"description": "bad signature"}})
async def webhook(channel: Literal["generic", "email", "whatsapp", "telegram"], request: Request,
                  background: BackgroundTasks) -> Any:
    """Inbound channel webhook. Signed with HMAC-SHA256 when WEBHOOK_SECRET is set (see docs/API.md).
    Telegram webhook mode is verified with X-Telegram-Bot-Api-Secret-Token instead."""
    s = get_settings()
    body = await request.body()
    if len(body) > 64_000:
        raise HTTPException(413, "payload too large")
    if channel == "telegram":
        token = request.headers.get("X-Telegram-Bot-Api-Secret-Token")
        if not s.telegram_webhook_secret or token != s.telegram_webhook_secret:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid Telegram secret token")
        checked = True
    else:
        checked = verify_webhook(s, body, request.headers.get("X-Webhook-Timestamp"),
                                 request.headers.get("X-Webhook-Signature"))
    try:
        payload = json.loads(body)
        msg = PARSERS[channel](payload)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HTTPException(422, "body is not valid JSON") from exc
    except IgnoredPayload as exc:
        return JSONResponse({"ignored": True, "reason": str(exc)}, status_code=200)
    except (PayloadError, ValidationError) as exc:
        detail = json.loads(exc.json(include_url=False)) if isinstance(exc, ValidationError) else str(exc)
        raise HTTPException(422, detail) from exc
    return _accept(msg, request, background, source="webhook", digest=hashlib.sha256(body).hexdigest(),
                   signature_checked=checked)


@app.post("/api/test-inbox", status_code=202, response_model=IngestResult, tags=["inbound"],
          dependencies=[Depends(require_api_key), Depends(inbound_rate_limit)])
async def test_inbox(payload: TestInboxMessage, request: Request, background: BackgroundTasks) -> IngestResult:
    """Inject a message as if it arrived on a channel. Reusing an event_id demonstrates duplicate handling."""
    s = get_settings()
    if payload.simulate_failure and not s.fault_injection_enabled:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "fault injection is disabled")
    event_id = payload.event_id or uuid.uuid4().hex[:12]
    msg = InboundMessage(channel=payload.channel, idempotency_key=f"{payload.channel}:{event_id}",
                         external_id=event_id, sender=payload.sender, subject=payload.subject, text=payload.text)
    digest = hashlib.sha256(payload.model_dump_json().encode()).hexdigest()
    return _accept(msg, request, background, source="test_inbox", digest=digest, signature_checked=False,
                   simulate=payload.simulate_failure)


@app.get("/api/test-inbox/samples", tags=["inbound"], dependencies=[Depends(require_api_key)])
def sample_messages() -> list[dict]:
    """Labelled synthetic messages (also used by the evaluation) the dashboard can send to the test inbox."""
    data = json.loads((DATA_DIR / "sample_messages.json").read_text(encoding="utf-8"))["messages"]
    return [{k: m[k] for k in ("id", "channel", "sender", "subject", "text") if k in m} | {"label": m["label"]}
            for m in data]


# --------------------------------------------------------------------------- #
# Dashboard API (X-API-Key)
# --------------------------------------------------------------------------- #
api = [Depends(require_api_key)]


@app.get("/api/health", tags=["meta"])
def health() -> dict:
    s = get_settings()
    return {"status": "ok", "env": s.app_env, "llm": {"provider": s.llm_provider, "model": s.llm_model},
            "auth_required": bool(s.app_api_key), "webhook_signing": bool(s.webhook_secret)}


@app.get("/api/meta", tags=["meta"], dependencies=api)
def meta(request: Request, session: Session = Depends(get_db)) -> dict:
    s = get_settings()
    provider = engine_of(request).provider
    return {
        "business": s.business_name, "channels": CHANNELS, "categories": CATEGORIES, "intents": INTENTS,
        "lead_statuses": LEAD_STATUSES, "failure_points": FAILURE_POINTS if s.fault_injection_enabled else [],
        "team": list(team_map(session).values()), "policy": POLICY_DOC, "prompts": prompt_versions(),
        "llm": {"provider": s.llm_provider, "model": s.llm_model, "configured": bool(provider and provider.configured)},
        "thresholds": {"min_classification_confidence": s.min_classification_confidence,
                       "min_knowledge_score": s.min_knowledge_score, "step_max_attempts": s.step_max_attempts,
                       "step_timeout_s": s.step_timeout_s, "lead_follow_up_hours": s.lead_follow_up_hours,
                       "sla_minutes": {p: s.sla_minutes(p) for p in ("high", "medium", "low")}},
        "outbound_mode": s.outbound_mode,
        "integrations": {"telegram": {"configured": bool(s.telegram_bot_token), "polling": s.telegram_polling,
                                      "live_send": s.outbound_mode == "live" and bool(s.telegram_bot_token)},
                         "email": "mock payloads (no approved provider)",
                         "whatsapp": "mock payloads (needs Meta business approval)"},
        "webhook_signing": bool(s.webhook_secret),
    }


@app.get("/api/conversations", tags=["inbox"], dependencies=api)
def conversations(status_: str | None = Query(None, alias="status", pattern="^(open|closed)$"),
                  category: str | None = Query(None, max_length=30), channel: str | None = Query(None, max_length=20),
                  priority: str | None = Query(None, pattern="^(low|medium|high)$"),
                  state: str | None = Query(None, max_length=30), q: str | None = Query(None, max_length=100),
                  limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0),
                  session: Session = Depends(get_db)) -> dict:
    return list_conversations(session, status=status_, category=category, channel=channel, priority=priority,
                              state=state, q=q, limit=limit, offset=offset)


@app.get("/api/conversations/{conversation_id}", tags=["inbox"], dependencies=api)
def conversation(conversation_id: str, session: Session = Depends(get_db)) -> dict:
    conv = session.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(404, "conversation not found")
    return conversation_detail(session, conv)


@app.post("/api/conversations/{conversation_id}/assign", tags=["inbox"], dependencies=api)
def assign(conversation_id: str, body: AssignRequest, session: Session = Depends(get_db)) -> dict:
    conv = session.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(404, "conversation not found")
    if session.get(TeamMember, body.assigned_to) is None:
        raise HTTPException(422, "unknown team member")
    conv.assigned_to = body.assigned_to
    audit(session, body.reviewer, "conversation_assigned", "conversation", conv.id, assigned_to=body.assigned_to)
    session.commit()
    return {"ok": True}


@app.post("/api/conversations/{conversation_id}/close", tags=["inbox"], dependencies=api)
def close(conversation_id: str, body: Reviewer, session: Session = Depends(get_db)) -> dict:
    conv = session.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(404, "conversation not found")
    conv.status = "closed"
    audit(session, body.reviewer, "conversation_closed", "conversation", conv.id)
    session.commit()
    return {"ok": True}


@app.get("/api/approvals", tags=["approvals"], dependencies=api)
def approval_queue(session: Session = Depends(get_db)) -> list[dict]:
    return approvals(session)


def _action(fn, *args):
    try:
        return fn(*args)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ActionError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/drafts/{draft_id}/approve", tags=["approvals"], dependencies=api)
def approve(draft_id: str, body: ApproveRequest, request: Request, background: BackgroundTasks) -> dict:
    """Human approval. Only after this can the reply be sent (sandbox by default)."""
    engine = engine_of(request)
    run_id = _action(engine.approve, draft_id, body.reviewer, body.body, body.note)
    background.add_task(engine.send_approved, run_id)
    return {"run_id": run_id, "state": "approved"}


@app.post("/api/drafts/{draft_id}/reject", tags=["approvals"], dependencies=api)
def reject(draft_id: str, body: RejectRequest, request: Request) -> dict:
    run_id = _action(engine_of(request).reject, draft_id, body.reviewer, body.note)
    return {"run_id": run_id, "state": "escalated"}


@app.post("/api/runs/{run_id}/drafts", tags=["approvals"], dependencies=api)
def write_reply(run_id: str, body: HumanDraftRequest, request: Request) -> dict:
    draft_id = _action(engine_of(request).human_draft, run_id, body.reviewer, body.body)
    return {"draft_id": draft_id}


@app.post("/api/runs/{run_id}/retry", tags=["workflows"], dependencies=api)
def retry(run_id: str, body: Reviewer, request: Request, background: BackgroundTasks) -> dict:
    engine = engine_of(request)
    step = _action(engine.prepare_retry, run_id, body.reviewer)
    background.add_task(engine.send_approved if step == "send" else engine.process, run_id)
    return {"run_id": run_id, "resumed_step": step}


@app.get("/api/workflows", tags=["workflows"], dependencies=api)
def workflows(state: str | None = Query(None, max_length=30), limit: int = Query(100, ge=1, le=500),
              session: Session = Depends(get_db)) -> list[dict]:
    return list_runs(session, state, limit)


@app.get("/api/webhook-events", tags=["workflows"], dependencies=api)
def deliveries(limit: int = Query(50, ge=1, le=200), session: Session = Depends(get_db)) -> list[dict]:
    return webhook_events(session, limit)


@app.get("/api/leads", tags=["crm"], dependencies=api)
def leads(session: Session = Depends(get_db)) -> list[dict]:
    team = team_map(session)
    return [lead_view(lead, team) for lead in session.scalars(select(Lead).order_by(Lead.score.desc(),
                                                                                     Lead.created_at))]


@app.patch("/api/leads/{lead_id}", tags=["crm"], dependencies=api)
def update_lead(lead_id: str, body: LeadUpdate, session: Session = Depends(get_db)) -> dict:
    lead = session.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(404, "lead not found")
    changes = {}
    if body.status and body.status != lead.status:
        changes["status"] = [lead.status, body.status]
        lead.status = body.status
        if body.status in ("won", "lost"):
            for r in lead.reminders:
                if r.status in ("pending", "due"):
                    r.status = "cancelled"
    if body.assigned_to:
        if session.get(TeamMember, body.assigned_to) is None:
            raise HTTPException(422, "unknown team member")
        changes["assigned_to"] = [lead.assigned_to, body.assigned_to]
        lead.assigned_to = body.assigned_to
    lead.updated_at = utcnow()
    audit(session, body.reviewer, "lead_updated", "lead", lead.id, changes=changes, note=body.note)
    session.commit()
    return lead_view(lead, team_map(session))


@app.post("/api/leads/{lead_id}/reminders", tags=["crm"], dependencies=api, status_code=201)
def add_reminder(lead_id: str, body: ReminderCreate, session: Session = Depends(get_db)) -> dict:
    lead = session.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(404, "lead not found")
    r = Reminder(lead_id=lead.id, due_at=utcnow() + timedelta(minutes=body.due_in_minutes),
                 note=body.note or "Follow up with the customer")
    session.add(r)
    session.flush()
    audit(session, body.reviewer, "reminder_scheduled", "reminder", r.id, lead_id=lead.id, due_at=r.due_at.isoformat())
    session.commit()
    return reminder_view(r)


@app.post("/api/reminders/{reminder_id}", tags=["crm"], dependencies=api)
def reminder_action(reminder_id: str, body: ReminderAction, session: Session = Depends(get_db)) -> dict:
    r = session.get(Reminder, reminder_id)
    if r is None:
        raise HTTPException(404, "reminder not found")
    if r.status not in ("pending", "due"):
        raise HTTPException(409, f"reminder is already {r.status}")
    if body.action == "done":
        r.status, r.completed_at, r.completed_by = "done", utcnow(), body.reviewer
    elif body.action == "cancel":
        r.status, r.completed_at, r.completed_by = "cancelled", utcnow(), body.reviewer
    else:
        r.status, r.due_at, r.notified_at = "pending", utcnow() + timedelta(minutes=body.snooze_minutes), None
    audit(session, body.reviewer, f"reminder_{body.action}", "reminder", r.id, lead_id=r.lead_id,
          due_at=r.due_at.isoformat())
    session.commit()
    return reminder_view(r)


@app.get("/api/reminders", tags=["crm"], dependencies=api)
def reminders(status_: str | None = Query(None, alias="status", pattern="^(pending|due|done|cancelled)$"),
              session: Session = Depends(get_db)) -> list[dict]:
    stmt = select(Reminder).order_by(Reminder.due_at)
    if status_:
        stmt = stmt.where(Reminder.status == status_)
    team = team_map(session)
    out = []
    for r in session.scalars(stmt.limit(200)):
        out.append({**reminder_view(r), "lead": {"id": r.lead.id, "status": r.lead.status, "interest": r.lead.interest,
                                                 "customer": r.lead.customer.name,
                                                 "assigned_to": team.get(r.lead.assigned_to),
                                                 "conversation_id": r.lead.conversation_id}})
    return out


@app.post("/api/scheduler/run", tags=["crm"], dependencies=api)
def run_scheduler_now() -> dict:
    """Run the reminder check immediately (it also runs every SCHEDULER_INTERVAL_S)."""
    return {"reminders_due": run_due_reminders()}


@app.get("/api/kb", tags=["knowledge"], dependencies=api)
def kb(session: Session = Depends(get_db)) -> list[dict]:
    return [{"id": a.id, "kind": a.kind, "title_en": a.title_en, "title_ar": a.title_ar, "body_en": a.body_en,
             "body_ar": a.body_ar, "tags": a.tags} for a in session.scalars(select(KBArticle).order_by(KBArticle.id))]


@app.get("/api/kb/search", tags=["knowledge"], dependencies=api)
def kb_search(q: str = Query(..., min_length=2, max_length=300)) -> list[dict]:
    return [h.as_dict() for h in get_index().search([q], k=5)]


@app.get("/api/metrics", tags=["meta"], dependencies=api)
def get_metrics(session: Session = Depends(get_db)) -> dict:
    return metrics(session)


@app.get("/api/stats/counters", tags=["meta"], dependencies=api)
def counters(session: Session = Depends(get_db)) -> dict:
    """Small badge counters for the navigation bar."""
    return {
        "approvals": session.scalar(select(func.count()).select_from(WorkflowRun)
                                    .where(WorkflowRun.state.in_(("awaiting_approval", "escalated")))),
        "failed": session.scalar(select(func.count()).select_from(WorkflowRun).where(WorkflowRun.state == "failed")),
        "reminders_due": session.scalar(select(func.count()).select_from(Reminder).where(Reminder.status == "due")),
    }
