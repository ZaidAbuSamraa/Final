"""Telegram long polling (getUpdates): a real messaging integration that needs no public URL.

Enabled with TELEGRAM_BOT_TOKEN + TELEGRAM_POLLING=true. Each update goes through the same ingestion
path as webhooks, with idempotency key telegram:<update_id>, so a re-delivered update is ignored.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import Callable

import httpx

from ..config import Settings
from ..ingest import ingest
from . import IgnoredPayload, PayloadError, parse_telegram

log = logging.getLogger("support_automation.telegram")


async def poll_forever(settings: Settings, on_new_run: Callable[[str], None], stop: asyncio.Event) -> None:
    base = f"{settings.telegram_api_base}/bot{settings.telegram_bot_token}"
    offset: int | None = None
    backoff = 1.0
    async with httpx.AsyncClient(timeout=35) as http:
        while not stop.is_set():
            try:
                params = {"timeout": 25, "allowed_updates": json.dumps(["message"])}
                if offset is not None:
                    params["offset"] = offset
                resp = await http.get(f"{base}/getUpdates", params=params)
                data = resp.json()
                if not data.get("ok"):
                    raise RuntimeError(f"getUpdates failed ({resp.status_code})")
                backoff = 1.0
                for update in data.get("result", []):
                    offset = update["update_id"] + 1
                    try:
                        msg = parse_telegram(update)
                    except (IgnoredPayload, PayloadError):
                        continue
                    digest = hashlib.sha256(json.dumps(update, sort_keys=True).encode()).hexdigest()
                    res = ingest(msg, settings, source="telegram_poll", payload_sha256=digest, signature_checked=True)
                    if not res.duplicate and res.run_id:
                        on_new_run(res.run_id)
            except Exception as exc:  # never log the URL: it contains the bot token
                log.warning("telegram polling error: %s; retrying in %.0fs", type(exc).__name__, backoff)
                try:
                    await asyncio.wait_for(stop.wait(), timeout=backoff)
                except TimeoutError:
                    pass
                backoff = min(backoff * 2, 60)
