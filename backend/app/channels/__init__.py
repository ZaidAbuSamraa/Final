"""Channel adapters: turn each provider's payload into one InboundMessage, and send approved replies.

Inbound payload shapes (see docs/API.md):
- generic  : our documented webhook (web forms, chat widgets, any integration)
- email    : inbound-email webhook in the common "inbound parse" shape (mock payloads: no mail provider approved)
- whatsapp : WhatsApp Cloud API webhook shape (mock payloads: needs Meta business approval)
- telegram : Telegram Bot API update (real integration when TELEGRAM_BOT_TOKEN is set)
"""
from __future__ import annotations

import re
from typing import Any

from ..schemas import GenericWebhook, InboundMessage, Sender


class PayloadError(ValueError):
    """The payload is malformed for its channel (-> HTTP 422)."""


class IgnoredPayload(Exception):
    """Valid delivery that carries no customer text (status updates, stickers...) -> HTTP 200, ignored."""


_FROM = re.compile(r"^\s*(?:\"?([^\"<]*)\"?\s*)?<([^>]+)>\s*$")


def parse_generic(body: dict[str, Any]) -> InboundMessage:
    w = GenericWebhook.model_validate(body)
    return InboundMessage(channel=w.channel, idempotency_key=f"{w.channel}:{w.event_id}", external_id=w.event_id,
                          sender=w.sender, subject=w.subject, text=w.text)


def parse_email(body: dict[str, Any]) -> InboundMessage:
    try:
        message_id = str(body["message_id"]).strip()
        raw_from = body["from"]
        text = body.get("text") or ""
    except (KeyError, TypeError) as exc:
        raise PayloadError(f"email payload missing field: {exc}") from exc
    if isinstance(raw_from, dict):
        name, email = raw_from.get("name"), raw_from.get("email")
    else:
        m = _FROM.match(str(raw_from))
        name, email = (m.group(1) or None, m.group(2)) if m else (None, str(raw_from))
    if not text.strip():
        raise IgnoredPayload("email without a text body")
    return InboundMessage(channel="email", idempotency_key=f"email:{message_id}", external_id=message_id[:120],
                          sender=Sender(name=(name or "").strip() or None, email=email), subject=body.get("subject"),
                          text=text)


def parse_whatsapp(body: dict[str, Any]) -> InboundMessage:
    try:
        value = body["entry"][0]["changes"][0]["value"]
    except (KeyError, IndexError, TypeError) as exc:
        raise PayloadError("not a WhatsApp Cloud API webhook payload") from exc
    messages = value.get("messages") or []
    if not messages:
        raise IgnoredPayload("status update without messages")
    msg = messages[0]
    if msg.get("type") != "text":
        raise IgnoredPayload(f"unsupported WhatsApp message type {msg.get('type')!r}")
    contacts = value.get("contacts") or [{}]
    name = (contacts[0].get("profile") or {}).get("name")
    return InboundMessage(channel="whatsapp", idempotency_key=f"whatsapp:{msg['id']}", external_id=msg["id"],
                          sender=Sender(name=name, phone="+" + str(msg.get("from", "")).lstrip("+")),
                          text=(msg.get("text") or {}).get("body", ""))


def parse_telegram(update: dict[str, Any]) -> InboundMessage:
    if "update_id" not in update:
        raise PayloadError("not a Telegram update")
    msg = update.get("message") or update.get("edited_message")
    if not msg or not msg.get("text"):
        raise IgnoredPayload("Telegram update without text")
    chat = msg.get("chat") or {}
    who = msg.get("from") or {}
    name = " ".join(x for x in (who.get("first_name"), who.get("last_name")) if x) or None
    return InboundMessage(channel="telegram", idempotency_key=f"telegram:{update['update_id']}",
                          external_id=str(msg.get("message_id")),
                          sender=Sender(name=name, telegram_chat_id=str(chat.get("id"))), text=msg["text"])


PARSERS = {"generic": parse_generic, "email": parse_email, "whatsapp": parse_whatsapp, "telegram": parse_telegram}
