"""Persistent workflow engine: one state machine per inbound message.

    received -> classified -> knowledge_retrieved -> crm_updated -> awaiting_approval | escalated
    awaiting_approval | escalated --(human approves)--> approved -> sent
    any automatic step --(retries exhausted)--> failed  (Retry resumes from the failed step)

Guarantees
- The state is stored after every step, in the same transaction as the step's writes, so a crash or
  restart resumes from the last completed step (see `resume_pending`) and a retried step never
  writes twice.
- Each step has a timeout and bounded retries with backoff; every attempt, retry, failure and
  transition is written to workflow_events (audit trail).
- No message leaves the system without a human approval: `send` only runs from the `approved` state,
  which only `approve` can set, and one approved draft can be sent at most once (UNIQUE draft_id).
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import db
from ..audit import audit
from ..channels.outbound import SendError, send
from ..config import Settings
from ..knowledge import articles_by_id, get_index
from ..llm import CallRecorder, LLMProvider
from ..models import (Classification, Conversation, Customer, Draft, Lead, LLMCall, Message, OutboundMessage,
                      Reminder, TeamMember, WorkflowEvent, WorkflowRun, utcnow)
from ..schemas import ClassificationOutput, Entities
from ..textutil import detect_injection, mask_contact
from . import ai
from .policy import decide, grounding_issues, holding_reply, template_answer

log = logging.getLogger("support_automation.workflow")

AUTOMATIC_STEPS: list[tuple[str, str]] = [  # (step, state it starts from)
    ("classify", "received"),
    ("retrieve", "classified"),
    ("crm", "knowledge_retrieved"),
    ("draft", "crm_updated"),
]
STEP_START_STATE = {step: state for step, state in AUTOMATIC_STEPS} | {"send": "approved"}
WAITING_STATES = ("awaiting_approval", "escalated")
INTERMEDIATE_STATES = ("received", "classified", "knowledge_retrieved", "crm_updated")


class StepError(Exception):
    def __init__(self, message: str, *, retryable: bool = True):
        super().__init__(message)
        self.retryable = retryable


class ActionError(Exception):
    """A human action that is not allowed in the current state (-> HTTP 409)."""


def _event(s: Session, run: WorkflowRun, step: str, status: str, *, to_state: str | None = None, attempt: int = 1,
           started: float | None = None, **detail: Any) -> None:
    s.add(WorkflowEvent(run_id=run.id, step=step, status=status, from_state=run.state, to_state=to_state,
                        attempt=attempt, duration_ms=int((time.perf_counter() - started) * 1000) if started else 0,
                        detail={k: v for k, v in detail.items() if v is not None}))


def _transition(s: Session, run: WorkflowRun, to_state: str, step: str, attempt: int, started: float,
                **detail: Any) -> None:
    _event(s, run, step, "ok", to_state=to_state, attempt=attempt, started=started, **detail)
    run.state = to_state
    run.updated_at = utcnow()


def _save_llm_calls(s: Session, run_id: str, recorder: CallRecorder) -> None:
    for r in recorder.records:
        s.add(LLMCall(run_id=run_id, purpose=r["purpose"], provider=r["provider"], model=r["model"],
                      prompt_name=r["prompt_name"], prompt_version=r["prompt_version"], prompt_hash=r["prompt_hash"],
                      ok=r["ok"], error=r["error"], latency_ms=r["latency_ms"], input_tokens=r["input_tokens"],
                      output_tokens=r["output_tokens"], estimated_cost_usd=r["estimated_cost_usd"]))


def _classification_output(c: Classification) -> ClassificationOutput:
    return ClassificationOutput(
        language=c.language, category=c.category, intent=c.intent, sentiment=c.sentiment, urgency=c.urgency,
        confidence=c.confidence, is_sensitive=c.is_sensitive, sensitive_reasons=list(c.sensitive_reasons),
        entities=Entities.model_validate(c.entities or {}), search_queries=list(c.search_queries), summary=c.summary)


class WorkflowEngine:
    def __init__(self, settings: Settings, provider: LLMProvider | None):
        self.settings = settings
        self.provider = provider
        self._locks: dict[str, asyncio.Lock] = {}  # one runner per workflow at a time
        self._slots = asyncio.Semaphore(max(1, settings.max_concurrent_workflows))  # bounded parallelism

    # ------------------------------------------------------------------ helpers
    def _context(self, run_id: str) -> dict[str, Any]:
        with db.SessionLocal() as s:
            run = s.get(WorkflowRun, run_id)
            msg = s.get(Message, run.message_id)
            earlier = s.scalars(select(Message).where(Message.conversation_id == run.conversation_id,
                                                      Message.created_at < msg.created_at)
                                .order_by(Message.created_at.desc()).limit(4)).all()
            c = s.scalars(select(Classification).where(Classification.message_id == msg.id)).first()
            return {
                "text": msg.body, "channel": msg.channel, "simulate": run.simulate_failure,
                "history": [{"direction": m.direction, "body": m.body} for m in reversed(earlier)],
                "classification": _classification_output(c) if c else None,
                "injection": bool(c and c.injection_suspected), "retrieved": list(run.retrieved or []),
                "message_created_at": msg.created_at,
            }

    def _lock(self, run_id: str) -> asyncio.Lock:
        return self._locks.setdefault(run_id, asyncio.Lock())

    # ------------------------------------------------------------------ automatic path
    async def process(self, run_id: str) -> str:
        """Run every automatic step that is due. Safe to call repeatedly (resumes where it stopped)."""
        async with self._slots, self._lock(run_id):
            for step, start_state in AUTOMATIC_STEPS:
                state = self._state(run_id)
                if state != start_state:
                    continue
                ok = await self._execute(run_id, step, getattr(self, f"_step_{step}"))
                if not ok:
                    break
            return self._state(run_id)

    def _state(self, run_id: str) -> str:
        with db.SessionLocal() as s:
            return s.get(WorkflowRun, run_id).state

    async def _execute(self, run_id: str, step: str, fn: Callable[[str, int, float], Awaitable[None]]) -> bool:
        attempts = self.settings.step_max_attempts
        for attempt in range(1, attempts + 1):
            started = time.perf_counter()
            try:
                await asyncio.wait_for(fn(run_id, attempt, started), timeout=self.settings.step_timeout_s)
                return True
            except StepError as exc:
                retryable, error = exc.retryable, str(exc)
            except TimeoutError:
                retryable, error = True, f"step timed out after {self.settings.step_timeout_s:g}s"
            except Exception as exc:  # unexpected bug: do not retry blindly, record and stop
                log.exception("run=%s step=%s crashed", run_id, step)
                retryable, error = False, f"{type(exc).__name__}: {exc}"[:500]
            last = not retryable or attempt == attempts
            with db.SessionLocal() as s:
                run = s.get(WorkflowRun, run_id)
                run.attempts = {**(run.attempts or {}), step: attempt}
                if last:
                    _event(s, run, step, "error", to_state="failed", attempt=attempt, started=started, error=error)
                    run.failed_step, run.error, run.state, run.updated_at = step, error, "failed", utcnow()
                    audit(s, "system", "workflow_failed", "workflow_run", run.id, step=step, error=error,
                          attempts=attempt)
                else:
                    _event(s, run, step, "retry", attempt=attempt, started=started, error=error)
                s.commit()
            if last:
                return False
            await asyncio.sleep(self.settings.step_retry_backoff_s * attempt)
        return False

    async def _step_classify(self, run_id: str, attempt: int, started: float) -> None:
        ctx = self._context(run_id)
        recorder = CallRecorder()
        res = await ai.classify(self.provider, self.settings, ctx["text"], ctx["channel"], ctx["history"], recorder,
                                fail=ctx["simulate"] == "llm")
        out = res.output
        with db.SessionLocal() as s:
            run = s.get(WorkflowRun, run_id)
            existing = s.scalars(select(Classification).where(Classification.message_id == run.message_id)).first()
            if existing:
                s.delete(existing)
                s.flush()
            s.add(Classification(
                message_id=run.message_id, language=out.language, category=out.category, intent=out.intent,
                sentiment=out.sentiment, urgency=out.urgency, confidence=out.confidence, is_sensitive=out.is_sensitive,
                sensitive_reasons=out.sensitive_reasons, injection_suspected=bool(res.injection),
                entities=out.entities.model_dump(), search_queries=out.search_queries, summary=out.summary,
                generated_by=res.generated_by, llm_error=res.llm_error))
            s.get(Conversation, run.conversation_id).category = out.category
            _save_llm_calls(s, run_id, recorder)
            _transition(s, run, "classified", "classify", attempt, started, category=out.category, intent=out.intent,
                        sentiment=out.sentiment, urgency=out.urgency, confidence=out.confidence,
                        generated_by=res.generated_by, llm_error=res.llm_error, injection=res.injection or None,
                        safety_net=res.safety_net or None)
            s.commit()

    async def _step_retrieve(self, run_id: str, attempt: int, started: float) -> None:
        ctx = self._context(run_id)
        if ctx["simulate"] == "knowledge":
            raise StepError("knowledge base unavailable (simulated failure)")
        c: ClassificationOutput = ctx["classification"]
        own = [ctx["text"], *c.entities.products]
        hits = [h.as_dict() for h in get_index().search([*own, *c.search_queries], k=3, primary=len(own))]
        with db.SessionLocal() as s:
            run = s.get(WorkflowRun, run_id)
            run.retrieved = hits
            _transition(s, run, "knowledge_retrieved", "retrieve", attempt, started,
                        top=[(h["id"], h["coverage"]) for h in hits])
            s.commit()

    async def _step_crm(self, run_id: str, attempt: int, started: float) -> None:
        ctx = self._context(run_id)
        if ctx["simulate"] == "crm":
            raise StepError("CRM update failed (simulated failure)")
        c: ClassificationOutput = ctx["classification"]
        top = max((h["coverage"] for h in ctx["retrieved"]), default=0.0)
        decision = decide(c, ["flag"] if ctx["injection"] else [], top, self.settings)
        with db.SessionLocal() as s:
            run = s.get(WorkflowRun, run_id)
            conv = s.get(Conversation, run.conversation_id)
            run.priority = decision.priority
            order = {"low": 0, "medium": 1, "high": 2}
            if order[decision.priority] >= order.get(conv.priority, 0):
                conv.priority = decision.priority
                due = ctx["message_created_at"] + timedelta(minutes=self.settings.sla_minutes(decision.priority))
                if conv.first_response_at is None and (conv.sla_due_at is None or due < conv.sla_due_at):
                    conv.sla_due_at = due
            assignee = self._assign(s, conv, decision.assignee_role)
            lead_info = self._update_lead(s, run, conv, c)
            _transition(s, run, "crm_updated", "crm", attempt, started, priority=decision.priority,
                        assigned_to=assignee, assignee_role=decision.assignee_role, sla_due_at=conv.sla_due_at.isoformat()
                        if conv.sla_due_at else None, **lead_info)
            s.commit()

    def _assign(self, s: Session, conv: Conversation, role: str) -> str | None:
        if conv.assigned_to:
            current = s.get(TeamMember, conv.assigned_to)
            if current and current.role == role:
                return conv.assigned_to
        members = s.scalars(select(TeamMember).where(TeamMember.role == role, TeamMember.active)).all()
        if not members:
            return conv.assigned_to
        load = {m.id: 0 for m in members}
        for (mid,) in s.execute(select(Conversation.assigned_to).where(Conversation.status == "open",
                                                                       Conversation.assigned_to.in_(load))):
            load[mid] += 1
        chosen = min(members, key=lambda m: (load[m.id], m.id))
        if conv.assigned_to != chosen.id:
            conv.assigned_to = chosen.id
            audit(s, "system", "conversation_assigned", "conversation", conv.id, assigned_to=chosen.id, role=role)
        return chosen.id

    def _update_lead(self, s: Session, run: WorkflowRun, conv: Conversation, c: ClassificationOutput) -> dict:
        is_lead = c.category == "sales_lead" or c.intent in ("bulk_order", "partnership")
        if not is_lead:
            return {}
        e = c.entities
        score = 20 + (30 if (e.quantity or 0) >= 10 else 0) + (20 if (e.company or conv.customer.company) else 0) + (15 if e.budget else 0) \
            + (10 if c.urgency != "low" else 0)
        interest = ", ".join(e.products)[:200] or c.summary[:200] or None
        lead = s.scalars(select(Lead).where(Lead.customer_id == conv.customer_id,
                                            Lead.status.not_in(("won", "lost")))).first()
        created = lead is None
        if created:
            lead = Lead(customer_id=conv.customer_id, conversation_id=conv.id, interest=interest, quantity=e.quantity,
                        score=min(score, 100), assigned_to=conv.assigned_to)
            s.add(lead)
            s.flush()
            audit(s, "system", "lead_created", "lead", lead.id, score=lead.score, interest=interest,
                  assigned_to=lead.assigned_to, run_id=run.id)
        else:
            lead.score = max(lead.score, min(score, 100))
            lead.interest = lead.interest or interest
            lead.quantity = lead.quantity or e.quantity
            lead.updated_at = utcnow()
        pending = s.scalars(select(Reminder).where(Reminder.lead_id == lead.id,
                                                   Reminder.status.in_(("pending", "due")))).first()
        reminder_id = None
        if pending is None:
            r = Reminder(lead_id=lead.id, due_at=utcnow() + timedelta(hours=self.settings.lead_follow_up_hours),
                         note="Follow up on the customer's enquiry")
            s.add(r)
            s.flush()
            reminder_id = r.id
            audit(s, "system", "reminder_scheduled", "reminder", r.id, lead_id=lead.id, due_at=r.due_at.isoformat())
        return {"lead_id": lead.id, "lead_created": created, "reminder_id": reminder_id}

    async def _step_draft(self, run_id: str, attempt: int, started: float) -> None:
        ctx = self._context(run_id)
        c: ClassificationOutput = ctx["classification"]
        retrieved = ctx["retrieved"]
        top = max((h["coverage"] for h in retrieved), default=0.0)
        decision = decide(c, ["flag"] if ctx["injection"] else [], top, self.settings)
        reasons = list(decision.reasons)
        language = "ar" if c.language == "ar" else "en"
        business = self.settings.business_name
        recorder = CallRecorder()
        rejected_llm_draft: tuple[str, list[str], list[str]] | None = None
        llm_error = None
        usable = [h["id"] for h in retrieved if h["coverage"] >= self.settings.min_knowledge_score / 2]
        articles = articles_by_id(usable)

        if decision.draft_mode == "holding":
            body, citations = holding_reply(language, business, c.category == "complaint")
            generated_by, kind = "template", "holding"
        else:
            res = await ai.draft_reply(self.provider, self.settings, ctx["text"], ctx["history"], c, articles, recorder,
                                       fail=ctx["simulate"] == "llm")
            llm_error = res.llm_error
            out = res.output
            generated_by, kind = "llm", "answer"
            if out is not None:
                issues = grounding_issues(out.reply, out.cited_article_ids, usable, articles, ctx["text"], language)
                if out.needs_human:
                    reasons.append("model_requested_human")
                if issues:
                    reasons.append("draft_failed_grounding")
                    rejected_llm_draft = (out.reply, out.cited_article_ids, issues)
                    out = None
                else:
                    body, citations = out.reply, out.cited_article_ids
            if out is None:  # LLM unavailable or draft rejected by grounding: grounded template
                if articles:
                    body, citations = template_answer(language, business, articles[0])
                    generated_by = "template"
                else:
                    body, citations = holding_reply(language, business, c.category == "complaint")
                    generated_by, kind = "template", "holding"

        route = "escalated" if reasons else "auto_draft"
        to_state = "escalated" if reasons else "awaiting_approval"
        with db.SessionLocal() as s:
            run = s.get(WorkflowRun, run_id)
            for d in s.scalars(select(Draft).where(Draft.run_id == run_id, Draft.status == "pending")):
                d.status = "superseded"
            version = len(s.scalars(select(Draft.id).where(Draft.run_id == run_id)).all()) + 1
            if rejected_llm_draft:
                s.add(Draft(run_id=run_id, version=version, body=rejected_llm_draft[0], language=language,
                            citations=rejected_llm_draft[1], generated_by="llm", kind="answer",
                            grounding_issues=rejected_llm_draft[2], status="rejected", created_by="ai",
                            review_note="rejected automatically by the grounding check"))
                version += 1
            draft = Draft(run_id=run_id, version=version, body=body, language=language, citations=citations,
                          generated_by=generated_by, kind=kind, created_by="ai" if generated_by == "llm" else "system")
            s.add(draft)
            run.route, run.escalation_reasons, run.decided_at = route, reasons, utcnow()
            _save_llm_calls(s, run_id, recorder)
            s.flush()
            _transition(s, run, to_state, "draft", attempt, started, route=route, reasons=reasons or None,
                        draft_id=draft.id, generated_by=generated_by, kind=kind, citations=citations or None,
                        llm_error=llm_error, grounding_issues=rejected_llm_draft[2] if rejected_llm_draft else None)
            audit(s, "system", "escalated" if reasons else "draft_ready", "workflow_run", run_id, reasons=reasons or None,
                  draft_id=draft.id, priority=run.priority)
            s.commit()

    # ------------------------------------------------------------------ human actions
    def approve(self, draft_id: str, reviewer: str, body: str | None, note: str | None) -> str:
        with db.SessionLocal() as s:
            draft = s.get(Draft, draft_id)
            if draft is None:
                raise LookupError("draft not found")
            run = s.get(WorkflowRun, draft.run_id)
            if run.state not in WAITING_STATES or draft.status != "pending":
                raise ActionError(f"cannot approve: run is {run.state}, draft is {draft.status}")
            started = time.perf_counter()
            edited = body is not None and body.strip() != draft.body.strip()
            if edited:
                draft.status = "superseded"
                final = Draft(run_id=run.id, version=draft.version + 1, body=body.strip(), language=draft.language,
                              citations=draft.citations, generated_by="human", kind=draft.kind, created_by=reviewer,
                              status="approved", reviewed_by=reviewer, reviewed_at=utcnow(), review_note=note)
                s.add(final)
                s.flush()
            else:
                final = draft
                draft.status, draft.reviewed_by, draft.reviewed_at, draft.review_note = "approved", reviewer, utcnow(), note
            run.reviewed_at = utcnow()
            _transition(s, run, "approved", "approve", 1, started, reviewer=reviewer, draft_id=final.id, edited=edited)
            audit(s, reviewer, "draft_approved", "draft", final.id, run_id=run.id, edited=edited, note=note)
            s.commit()
            return run.id

    def reject(self, draft_id: str, reviewer: str, note: str) -> str:
        with db.SessionLocal() as s:
            draft = s.get(Draft, draft_id)
            if draft is None:
                raise LookupError("draft not found")
            run = s.get(WorkflowRun, draft.run_id)
            if run.state not in WAITING_STATES or draft.status != "pending":
                raise ActionError(f"cannot reject: run is {run.state}, draft is {draft.status}")
            draft.status, draft.reviewed_by, draft.reviewed_at, draft.review_note = "rejected", reviewer, utcnow(), note
            run.escalation_reasons = [*(run.escalation_reasons or []), "draft_rejected_by_reviewer"]
            run.route = "escalated"
            _transition(s, run, "escalated", "reject", 1, time.perf_counter(), reviewer=reviewer, note=note)
            audit(s, reviewer, "draft_rejected", "draft", draft.id, run_id=run.id, note=note)
            s.commit()
            return run.id

    def human_draft(self, run_id: str, reviewer: str, body: str) -> str:
        with db.SessionLocal() as s:
            run = s.get(WorkflowRun, run_id)
            if run is None:
                raise LookupError("workflow run not found")
            if run.state not in WAITING_STATES:
                raise ActionError(f"cannot add a reply: run is {run.state}")
            for d in s.scalars(select(Draft).where(Draft.run_id == run_id, Draft.status == "pending")):
                d.status = "superseded"
            version = len(s.scalars(select(Draft.id).where(Draft.run_id == run_id)).all()) + 1
            lang = s.scalars(select(Classification.language).join(Message, Message.id == Classification.message_id)
                             .where(Message.id == run.message_id)).first() or "en"
            draft = Draft(run_id=run_id, version=version, body=body.strip(), language=lang, citations=[],
                          generated_by="human", kind="answer", created_by=reviewer)
            s.add(draft)
            s.flush()
            _event(s, run, "human_draft", "info", attempt=1, draft_id=draft.id, reviewer=reviewer)
            audit(s, reviewer, "human_draft_written", "draft", draft.id, run_id=run_id)
            s.commit()
            return draft.id

    def prepare_retry(self, run_id: str, reviewer: str) -> str:
        """Put a failed run back to the state its failed step starts from. Returns the step to resume."""
        with db.SessionLocal() as s:
            run = s.get(WorkflowRun, run_id)
            if run is None:
                raise LookupError("workflow run not found")
            if run.state != "failed" or not run.failed_step:
                raise ActionError(f"only failed runs can be retried (run is {run.state})")
            step = run.failed_step
            restart = STEP_START_STATE[step]
            _event(s, run, "retry_requested", "info", to_state=restart, reviewer=reviewer, failed_step=step)
            audit(s, reviewer, "workflow_retry_requested", "workflow_run", run.id, failed_step=step, error=run.error)
            run.state, run.failed_step, run.error, run.simulate_failure = restart, None, None, None
            run.attempts = {**(run.attempts or {}), step: 0}
            s.commit()
            return step

    async def send_approved(self, run_id: str) -> str:
        async with self._lock(run_id):
            if self._state(run_id) == "approved":
                await self._execute(run_id, "send", self._step_send)
            return self._state(run_id)

    async def _step_send(self, run_id: str, attempt: int, started: float) -> None:
        with db.SessionLocal() as s:
            run = s.get(WorkflowRun, run_id)
            draft = s.scalars(select(Draft).where(Draft.run_id == run_id, Draft.status == "approved")
                              .order_by(Draft.version.desc())).first()
            if draft is None:
                raise StepError("no approved draft to send", retryable=False)
            conv = s.get(Conversation, run.conversation_id)
            customer = s.get(Customer, conv.customer_id)
            reviewer = draft.reviewed_by or "unknown"
            out = s.scalars(select(OutboundMessage).where(OutboundMessage.draft_id == draft.id)).first()
            if out is None:
                recipient = customer.email or customer.phone or customer.telegram_chat_id
                out = OutboundMessage(run_id=run_id, draft_id=draft.id, channel=conv.channel,
                                      recipient=mask_contact(recipient), body=draft.body, approved_by=reviewer)
                s.add(out)
                s.commit()
            if out.status == "sent":  # already delivered (idempotent)
                return
            out_id, channel, body = out.id, conv.channel, draft.body
            simulate = run.simulate_failure == "send"
            s.expunge(customer)
        try:
            async with httpx.AsyncClient() as http:
                result = await send(self.settings, http, channel, customer, body, fail=simulate)
        except SendError as exc:
            with db.SessionLocal() as s:
                out = s.get(OutboundMessage, out_id)
                out.attempts += 1
                out.status, out.error = "failed", str(exc)
                s.commit()
            raise StepError(str(exc), retryable=exc.retryable) from exc
        with db.SessionLocal() as s:
            run = s.get(WorkflowRun, run_id)
            out = s.get(OutboundMessage, out_id)
            conv = s.get(Conversation, run.conversation_id)
            now = utcnow()
            out.attempts += 1
            out.status, out.error, out.sandbox, out.provider_message_id, out.sent_at = (
                "sent", None, result.sandbox, result.provider_message_id, now)
            s.add(Message(conversation_id=conv.id, direction="outbound", channel=conv.channel, body=out.body,
                          sandbox=result.sandbox, external_id=result.provider_message_id, created_at=now))
            conv.last_message_at = now
            if conv.first_response_at is None:
                conv.first_response_at = now
            run.sent_at = now
            _transition(s, run, "sent", "send", attempt, started, sandbox=result.sandbox,
                        provider_message_id=result.provider_message_id, note=result.note)
            audit(s, "system", "reply_sent", "outbound_message", out.id, run_id=run_id, sandbox=result.sandbox,
                  approved_by=out.approved_by, channel=conv.channel)
            s.commit()


def resume_pending(engine: WorkflowEngine) -> list[str]:
    """Run ids left in an intermediate state (e.g. the server stopped mid-workflow)."""
    with db.SessionLocal() as s:
        return list(s.scalars(select(WorkflowRun.id).where(WorkflowRun.state.in_(INTERMEDIATE_STATES + ("approved",)))))
