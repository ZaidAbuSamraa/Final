"""Sending approved replies.

Nothing is sent unless a human approved the draft (the engine only calls `send` from the approval path).
OUTBOUND_MODE=sandbox (default): the reply is recorded as a simulated delivery and never leaves the system.
OUTBOUND_MODE=live: Telegram replies go out through the Bot API when TELEGRAM_BOT_TOKEN is set; email and
WhatsApp stay simulated because no provider account is approved for this project.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

import httpx

from ..config import Settings
from ..models import Customer


class SendError(Exception):
    def __init__(self, message: str, *, retryable: bool):
        super().__init__(message)
        self.retryable = retryable


@dataclass
class SendResult:
    sandbox: bool
    provider_message_id: str
    note: str = ""


async def send(settings: Settings, http: httpx.AsyncClient, channel: str, customer: Customer, body: str,
               *, fail: bool = False) -> SendResult:
    if fail:
        raise SendError("simulated delivery failure (fault injection)", retryable=True)
    live_telegram = (settings.outbound_mode == "live" and channel == "telegram" and settings.telegram_bot_token
                     and customer.telegram_chat_id)
    if not live_telegram:
        note = "sandbox mode" if settings.outbound_mode != "live" else f"no approved live provider for {channel}"
        return SendResult(True, f"sandbox-{uuid.uuid4().hex[:10]}", note)
    url = f"{settings.telegram_api_base}/bot{settings.telegram_bot_token}/sendMessage"
    try:
        resp = await http.post(url, json={"chat_id": customer.telegram_chat_id, "text": body}, timeout=15)
    except httpx.HTTPError as exc:
        raise SendError(f"Telegram unreachable: {type(exc).__name__}", retryable=True) from exc
    if resp.status_code == 429 or resp.status_code >= 500:
        raise SendError(f"Telegram returned {resp.status_code}", retryable=True)
    data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
    if resp.status_code != 200 or not data.get("ok"):
        raise SendError(f"Telegram rejected the message ({resp.status_code}: {data.get('description', '')[:80]})",
                        retryable=False)
    return SendResult(False, str(data["result"]["message_id"]), "sent via Telegram Bot API")
