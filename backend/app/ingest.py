"""Inbound ingestion: idempotency, customer/conversation matching and workflow creation.

Idempotency: every delivery carries a key (provider message/event/update ID). The key has a UNIQUE
constraint in webhook_events, so a duplicate delivery, even a concurrent one, can never create a second
message or workflow run; it only increments duplicate_count and is logged in the audit trail.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import db
from .audit import audit
from .config import Settings
from .models import Conversation, Customer, Message, WebhookEvent, WorkflowEvent, WorkflowRun, utcnow
from .schemas import IngestResult, InboundMessage


def _find_or_create_customer(s: Session, msg: InboundMessage) -> Customer:
    snd = msg.sender
    conds = []
    if snd.email:
        conds.append(Customer.email == snd.email)
    if snd.phone:
        conds.append(Customer.phone == snd.phone)
    if snd.telegram_chat_id:
        conds.append(Customer.telegram_chat_id == snd.telegram_chat_id)
    customer = s.scalars(select(Customer).where(or_(*conds)).limit(1)).first() if conds else None
    if customer is None:
        customer = Customer(name=snd.name, email=snd.email, phone=snd.phone, telegram_chat_id=snd.telegram_chat_id,
                            company=snd.company, is_synthetic=msg.channel != "telegram")
        s.add(customer)
        s.flush()
    else:  # fill gaps only; never overwrite what we have
        for field in ("name", "email", "phone", "telegram_chat_id", "company"):
            if getattr(customer, field) is None and getattr(snd, field):
                setattr(customer, field, getattr(snd, field))
    return customer


def _find_or_create_conversation(s: Session, customer: Customer, msg: InboundMessage,
                                 settings: Settings) -> Conversation:
    since = utcnow() - timedelta(days=settings.conversation_reuse_days)
    conv = s.scalars(
        select(Conversation)
        .where(Conversation.customer_id == customer.id, Conversation.channel == msg.channel,
               Conversation.status == "open", Conversation.last_message_at >= since)
        .order_by(Conversation.last_message_at.desc()).limit(1)
    ).first()
    if conv is None:
        conv = Conversation(customer_id=customer.id, channel=msg.channel, subject=msg.subject)
        s.add(conv)
        s.flush()
    return conv


def _duplicate(s: Session, key: str) -> IngestResult | None:
    ev = s.scalars(select(WebhookEvent).where(WebhookEvent.idempotency_key == key)).first()
    if ev is None:
        return None
    ev.duplicate_count += 1
    ev.last_duplicate_at = utcnow()
    audit(s, "system", "webhook_duplicate_ignored", "webhook_event", ev.id, idempotency_key=key,
          duplicate_count=ev.duplicate_count)
    run = s.scalars(select(WorkflowRun).where(WorkflowRun.message_id == ev.message_id)).first() if ev.message_id \
        else None
    return IngestResult(duplicate=True, message_id=ev.message_id, conversation_id=run.conversation_id if run else None,
                        run_id=run.id if run else None, webhook_event_id=ev.id, duplicate_count=ev.duplicate_count)


def ingest(msg: InboundMessage, settings: Settings, *, source: str, payload_sha256: str, signature_checked: bool,
           simulate_failure: str | None = None) -> IngestResult:
    with db.SessionLocal() as s:
        dup = _duplicate(s, msg.idempotency_key)
        if dup:
            s.commit()
            return dup
        try:
            customer = _find_or_create_customer(s, msg)
            conv = _find_or_create_conversation(s, customer, msg, settings)
            now = utcnow()
            message = Message(conversation_id=conv.id, direction="inbound", channel=msg.channel,
                              external_id=msg.external_id, subject=msg.subject, body=msg.text, created_at=now)
            s.add(message)
            s.flush()
            conv.last_message_at = now
            conv.status = "open"
            ev = WebhookEvent(channel=msg.channel, idempotency_key=msg.idempotency_key, payload_sha256=payload_sha256,
                              source=source, signature_checked=signature_checked, message_id=message.id)
            run = WorkflowRun(message_id=message.id, conversation_id=conv.id, state="received",
                              simulate_failure=simulate_failure if settings.fault_injection_enabled else None)
            s.add_all([ev, run])
            s.flush()
            s.add(WorkflowEvent(run_id=run.id, step="receive", status="ok", from_state=None, to_state="received",
                                attempt=1, duration_ms=0, detail={"source": source, "channel": msg.channel,
                                                                   "signature_checked": signature_checked}))
            audit(s, f"channel:{msg.channel}", "message_received", "message", message.id, source=source,
                  conversation_id=conv.id, run_id=run.id, signature_checked=signature_checked,
                  simulate_failure=run.simulate_failure)
            s.commit()
            return IngestResult(duplicate=False, message_id=message.id, conversation_id=conv.id, run_id=run.id,
                                webhook_event_id=ev.id)
        except IntegrityError:
            # A concurrent delivery with the same key won the race: treat this one as the duplicate.
            s.rollback()
            dup = _duplicate(s, msg.idempotency_key)
            s.commit()
            if dup is None:
                raise
            return dup
