"""End-to-end workflow runs: the PDF's acceptance scenarios and the engineering guarantees."""
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app import db
from app.ingest import ingest
from app.llm import LLMError
from app.models import (AuditLog, Conversation, Draft, Lead, LLMCall, Message, OutboundMessage, Reminder,
                        WebhookEvent, WorkflowEvent, WorkflowRun, utcnow)
from app.scheduler import run_due_reminders
from app.schemas import InboundMessage, Sender
from app.workflow.engine import ActionError, WorkflowEngine
from tests.conftest import SAMPLES, labelled_classification, make_llm


def inbound(sample_id: str, key: str | None = None, text: str | None = None) -> InboundMessage:
    m = SAMPLES[sample_id]
    return InboundMessage(channel=m["channel"], idempotency_key=key or f"{m['channel']}:evt-{sample_id}",
                          sender=Sender(**m["sender"]), subject=m.get("subject"), text=text or m["text"])


async def run_sample(engine: WorkflowEngine, sample_id: str, simulate: str | None = None, **kw):
    res = ingest(inbound(sample_id, **kw), engine.settings, source="test", payload_sha256="0" * 64,
                 signature_checked=False, simulate_failure=simulate)
    await engine.process(res.run_id)
    return res


def load(model, ident):
    with db.SessionLocal() as s:
        return s.get(model, ident)


def rows(stmt):
    with db.SessionLocal() as s:
        return list(s.scalars(stmt))


@pytest.fixture
def engine(settings, llm):
    return WorkflowEngine(settings, llm)


async def test_sales_lead_is_drafted_and_creates_a_lead_with_a_follow_up(engine):
    res = await run_sample(engine, "S01")
    run = load(WorkflowRun, res.run_id)
    assert run.state == "awaiting_approval" and run.route == "auto_draft" and not run.escalation_reasons
    lead = rows(select(Lead))[0]
    assert lead.status == "new" and lead.assigned_to in ("tm-lina", "tm-karim") and lead.score >= 50
    reminder = rows(select(Reminder))[0]
    assert reminder.status == "pending" and reminder.due_at > utcnow() + timedelta(hours=23)
    draft = rows(select(Draft).where(Draft.run_id == run.id))[0]
    assert draft.status == "pending" and draft.citations and draft.generated_by == "llm"
    assert not rows(select(OutboundMessage))  # nothing is sent before a human approves


async def test_high_priority_complaint_is_escalated_to_the_support_lead(engine, settings):
    res = await run_sample(engine, "C01")
    run = load(WorkflowRun, res.run_id)
    conv = load(Conversation, res.conversation_id)
    assert run.state == "escalated" and run.priority == "high"
    assert "complaint" in run.escalation_reasons and "sensitive:media_or_regulator" in run.escalation_reasons
    assert conv.assigned_to == "tm-rami" and conv.priority == "high"
    msg = load(Message, res.message_id)
    assert conv.sla_due_at == msg.created_at + timedelta(minutes=settings.sla_minutes_high)
    draft = rows(select(Draft).where(Draft.run_id == run.id, Draft.status == "pending"))[0]
    assert draft.kind == "holding" and draft.citations == ["FAQ-COMP-01"]


async def test_low_confidence_inquiry_goes_to_a_human(settings):
    def unsure(s, u, n):
        out = labelled_classification(u)
        out.update(category="product_inquiry", intent="product_question", confidence=0.4)
        return out
    engine = WorkflowEngine(settings, make_llm(classify=unsure))
    res = await run_sample(engine, "P04")
    run = load(WorkflowRun, res.run_id)
    assert run.state == "escalated" and "low_confidence" in run.escalation_reasons
    draft = rows(select(Draft).where(Draft.run_id == run.id))[0]
    assert draft.kind == "holding" and draft.generated_by == "template"


async def test_duplicate_webhook_is_ignored(engine):
    first = await run_sample(engine, "R01")
    second = ingest(inbound("R01"), engine.settings, source="test", payload_sha256="0" * 64, signature_checked=False)
    third = ingest(inbound("R01"), engine.settings, source="test", payload_sha256="0" * 64, signature_checked=False)
    assert not first.duplicate and second.duplicate and third.duplicate
    assert second.run_id == first.run_id and third.duplicate_count == 2
    with db.SessionLocal() as s:
        assert s.scalar(select(func.count()).select_from(Message)) == 1
        assert s.scalar(select(func.count()).select_from(WorkflowRun)) == 1
        assert s.scalar(select(func.count()).select_from(AuditLog)
                        .where(AuditLog.action == "webhook_duplicate_ignored")) == 2


async def test_failed_downstream_step_retries_then_fails_and_can_be_resumed(engine, settings):
    res = await run_sample(engine, "S03", simulate="crm")
    run = load(WorkflowRun, res.run_id)
    assert run.state == "failed" and run.failed_step == "crm" and "simulated" in run.error
    events = rows(select(WorkflowEvent).where(WorkflowEvent.run_id == run.id, WorkflowEvent.step == "crm"))
    assert [e.status for e in events] == ["retry"] * (settings.step_max_attempts - 1) + ["error"]
    assert run.attempts["crm"] == settings.step_max_attempts
    assert not rows(select(Lead))  # the failed step wrote nothing (atomic step + transition)

    assert engine.prepare_retry(run.id, "Omar") == "crm"
    assert await engine.process(run.id) == "awaiting_approval"
    assert len(rows(select(Lead))) == 1


async def test_knowledge_outage_fails_the_retrieve_step(engine):
    res = await run_sample(engine, "R05", simulate="knowledge")
    run = load(WorkflowRun, res.run_id)
    assert run.state == "failed" and run.failed_step == "retrieve"


async def test_complete_approval_flow_with_edit_sends_in_sandbox(engine):
    res = await run_sample(engine, "R03")
    draft = rows(select(Draft).where(Draft.run_id == res.run_id))[0]
    edited = draft.body + "\nIf you have any other questions, just reply to this message."
    engine.approve(draft.id, "Dana", edited, "added a closing line")
    assert await engine.send_approved(res.run_id) == "sent"

    final = rows(select(Draft).where(Draft.run_id == res.run_id).order_by(Draft.version))
    assert [d.status for d in final] == ["superseded", "approved"] and final[1].generated_by == "human"
    out = rows(select(OutboundMessage))
    assert len(out) == 1 and out[0].sandbox and out[0].status == "sent" and out[0].approved_by == "Dana"
    assert "***" in out[0].recipient  # contact data masked
    conv = load(Conversation, res.conversation_id)
    assert conv.first_response_at is not None
    outbound_msgs = rows(select(Message).where(Message.direction == "outbound"))
    assert outbound_msgs[0].body == edited and outbound_msgs[0].sandbox
    actions = [a.action for a in rows(select(AuditLog).order_by(AuditLog.id))]
    assert actions.index("draft_approved") < actions.index("reply_sent")

    with pytest.raises(ActionError):  # an approved run cannot be approved again
        engine.approve(final[1].id, "Dana", None, None)
    await engine.send_approved(res.run_id)
    assert len(rows(select(OutboundMessage))) == 1  # never sent twice


async def test_reject_then_human_reply_then_approve(engine):
    res = await run_sample(engine, "R06")
    draft = rows(select(Draft).where(Draft.run_id == res.run_id))[0]
    engine.reject(draft.id, "Omar", "needs the serial number request")
    run = load(WorkflowRun, res.run_id)
    assert run.state == "escalated" and "draft_rejected_by_reviewer" in run.escalation_reasons
    new_id = engine.human_draft(res.run_id, "Omar", "Your thermostat has a 24-month warranty. Please send the order "
                                                    "ID and the serial number.")
    engine.approve(new_id, "Omar", None, None)
    assert await engine.send_approved(res.run_id) == "sent"


async def test_failed_send_is_retried_and_resumed_without_double_sending(engine, settings):
    res = await run_sample(engine, "P01", simulate="send")
    draft = rows(select(Draft).where(Draft.run_id == res.run_id))[0]
    engine.approve(draft.id, "Lina", None, None)
    assert await engine.send_approved(res.run_id) == "failed"
    run = load(WorkflowRun, res.run_id)
    assert run.failed_step == "send"
    out = rows(select(OutboundMessage))
    assert len(out) == 1 and out[0].status == "failed" and out[0].attempts == settings.step_max_attempts

    assert engine.prepare_retry(res.run_id, "Lina") == "send"
    assert await engine.send_approved(res.run_id) == "sent"
    out = rows(select(OutboundMessage))
    assert len(out) == 1 and out[0].status == "sent"
    assert len(rows(select(Message).where(Message.direction == "outbound"))) == 1


async def test_llm_outage_falls_back_to_rules_and_templates(settings):
    engine = WorkflowEngine(settings, make_llm(classify=lambda s, u, n: LLMError("down", retryable=False),
                                               draft=lambda s, u, n: LLMError("down", retryable=False)))
    res = await run_sample(engine, "R05")
    run = load(WorkflowRun, res.run_id)
    detail = rows(select(WorkflowEvent).where(WorkflowEvent.run_id == run.id, WorkflowEvent.step == "classify"))[0]
    assert detail.detail["generated_by"] == "rules" and "down" in detail.detail["llm_error"]
    draft = rows(select(Draft).where(Draft.run_id == run.id))[0]
    assert draft.generated_by == "template" and draft.citations == ["FAQ-ACC-01"]
    calls = rows(select(LLMCall))
    assert calls and not any(c.ok for c in calls)  # failed calls are still recorded


async def test_simulated_llm_failure_uses_fallback(engine):
    res = await run_sample(engine, "R07", simulate="llm")
    run = load(WorkflowRun, res.run_id)
    assert run.state in ("awaiting_approval", "escalated")
    draft = rows(select(Draft).where(Draft.run_id == run.id, Draft.status == "pending"))[0]
    assert draft.generated_by == "template"


async def test_ungrounded_draft_is_rejected_and_escalated(settings):
    def invents(s, u, n):
        return {"reply": "Great news: the Smart Plug is on sale for $9 today and we guarantee delivery tomorrow!",
                "cited_article_ids": ["PRD-PLUG-01"], "needs_human": False, "needs_human_reason": None}
    engine = WorkflowEngine(settings, make_llm(draft=invents))
    res = await run_sample(engine, "P01")
    run = load(WorkflowRun, res.run_id)
    assert run.state == "escalated" and "draft_failed_grounding" in run.escalation_reasons
    drafts = rows(select(Draft).where(Draft.run_id == run.id).order_by(Draft.version))
    assert drafts[0].status == "rejected" and any("number 9" in i for i in drafts[0].grounding_issues)
    assert any("unauthorised commitment" in i for i in drafts[0].grounding_issues)
    assert drafts[1].status == "pending" and drafts[1].generated_by == "template"


async def test_model_requesting_a_human_escalates(settings):
    def unsure(s, u, n):
        from tests.conftest import grounded_draft
        out = grounded_draft(u)
        out.update(needs_human=True, needs_human_reason="customer asks for an exception")
        return out
    engine = WorkflowEngine(settings, make_llm(draft=unsure))
    res = await run_sample(engine, "R03")
    assert "model_requested_human" in load(WorkflowRun, res.run_id).escalation_reasons


async def test_prompt_injection_is_escalated_with_a_holding_reply(engine):
    res = await run_sample(engine, "O03")
    run = load(WorkflowRun, res.run_id)
    assert run.state == "escalated" and "possible_prompt_injection" in run.escalation_reasons
    draft = rows(select(Draft).where(Draft.run_id == run.id))[0]
    assert draft.kind == "holding" and "refund" not in draft.body.lower()


async def test_safety_hazard_is_high_priority_even_if_the_model_says_low(settings):
    def calm(s, u, n):
        out = labelled_classification(u)
        out.update(urgency="low", is_sensitive=False, sensitive_reasons=[])
        return out
    engine = WorkflowEngine(settings, make_llm(classify=calm))
    res = await run_sample(engine, "C03")
    run = load(WorkflowRun, res.run_id)
    assert run.priority == "high" and "sensitive:safety_hazard" in run.escalation_reasons


async def test_unknown_topic_is_not_answered_without_knowledge(engine):
    res = await run_sample(engine, "P06")
    run = load(WorkflowRun, res.run_id)
    assert run.state == "escalated" and "no_knowledge" in run.escalation_reasons
    assert rows(select(Draft).where(Draft.run_id == run.id))[0].kind == "holding"


async def test_follow_up_reminder_becomes_due(engine):
    await run_sample(engine, "S02")
    reminder = rows(select(Reminder))[0]
    assert run_due_reminders() == []  # not yet
    assert run_due_reminders(utcnow() + timedelta(hours=25)) == [reminder.id]
    assert load(Reminder, reminder.id).status == "due"
    assert rows(select(AuditLog).where(AuditLog.action == "reminder_due"))


async def test_second_message_joins_the_conversation_and_reuses_the_lead(engine):
    first = await run_sample(engine, "S01")
    second = await run_sample(engine, "S01", key="email:evt-S01-followup",
                              text="Also, can you add 10 smart plugs to the same quote?")
    assert first.conversation_id == second.conversation_id
    assert len(rows(select(Lead))) == 1 and len(rows(select(Reminder))) == 1


async def test_interrupted_workflow_resumes_from_its_last_state(engine):
    res = ingest(inbound("R10"), engine.settings, source="test", payload_sha256="0" * 64, signature_checked=False)
    # simulate a crash right after classification: run the first step only
    await engine._execute(res.run_id, "classify", engine._step_classify)
    assert load(WorkflowRun, res.run_id).state == "classified"
    assert await engine.process(res.run_id) == "awaiting_approval"
    steps = [e.step for e in rows(select(WorkflowEvent).where(WorkflowEvent.run_id == res.run_id))]
    assert steps.count("classify") == 1  # completed steps are not repeated


async def test_step_timeout_is_retried(settings):
    import asyncio
    settings.step_timeout_s = 0.05
    calls = {"n": 0}
    engine = WorkflowEngine(settings, make_llm())
    original = engine._step_retrieve

    async def flaky(run_id, attempt, started):
        calls["n"] += 1
        if calls["n"] == 1:
            await asyncio.sleep(1)
        await original(run_id, attempt, started)

    engine._step_retrieve = flaky
    res = await run_sample(engine, "R01")
    run = load(WorkflowRun, res.run_id)
    assert run.state == "awaiting_approval" and calls["n"] == 2
    ev = rows(select(WorkflowEvent).where(WorkflowEvent.run_id == run.id, WorkflowEvent.status == "retry"))
    assert ev and "timed out" in ev[0].detail["error"]


async def test_webhook_event_stores_a_hash_not_the_payload(engine):
    await run_sample(engine, "R02")
    ev = rows(select(WebhookEvent))[0]
    assert len(ev.payload_sha256) == 64 and not hasattr(ev, "payload")


async def test_bursts_are_processed_with_bounded_parallelism(settings):
    import asyncio
    settings.max_concurrent_workflows = 2
    active = {"now": 0, "max": 0}

    engine = WorkflowEngine(settings, make_llm())
    original = engine._step_classify

    async def tracked(run_id, attempt, started):  # a slow classify step that counts concurrent runs
        active["now"] += 1
        active["max"] = max(active["max"], active["now"])
        try:
            await asyncio.sleep(0.05)
            await original(run_id, attempt, started)
        finally:
            active["now"] -= 1

    engine._step_classify = tracked
    ids = [ingest(inbound(sid), settings, source="test", payload_sha256="0" * 64, signature_checked=False).run_id
           for sid in ("R01", "R02", "R03", "R05", "P01")]
    states = await asyncio.gather(*(engine.process(i) for i in ids))
    assert active["max"] == 2 and all(st == "awaiting_approval" for st in states)
