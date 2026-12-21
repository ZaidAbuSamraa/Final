"""Access control: dashboard API key, signed webhooks, rate limiting and log redaction."""
from __future__ import annotations

import hashlib
import hmac
import re
import time
from collections import defaultdict, deque

from fastapi import Header, HTTPException, Request, status

from .config import Settings, get_settings

_SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"gsk_[A-Za-z0-9]{20,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"\d{6,}:[A-Za-z0-9_\-]{30,}"),  # Telegram bot token
    re.compile(r"(?i)(api[_-]?key|authorization|x-api-key|password)\s*[:=]\s*\S+"),
    re.compile(r"\b(?:\d[ -]?){13,19}\b"),  # card-number-like digit runs
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),  # e-mail addresses
]


def redact(text: str, limit: int = 120) -> str:
    """Safe-for-logs text: secrets, card numbers and e-mails masked, length capped."""
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    text = text.replace("\n", " ")
    return text if len(text) <= limit else text[:limit] + "…"


async def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    expected = get_settings().app_api_key
    if not expected:
        return  # auth disabled (local development only; documented in README)
    if not x_api_key or not hmac.compare_digest(x_api_key.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing or invalid X-API-Key")


def sign(secret: str, timestamp: str, body: bytes) -> str:
    """Signature a sender must put in X-Webhook-Signature: sha256=HMAC(secret, "<timestamp>.<body>")."""
    mac = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return f"sha256={mac}"


def verify_webhook(settings: Settings, body: bytes, timestamp: str | None, signature: str | None) -> bool:
    """True if verified, False if verification is disabled (no secret). Raises 401 on a bad signature."""
    if not settings.webhook_secret:
        if settings.is_production:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "webhook signing is required in production")
        return False
    if not timestamp or not signature:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing X-Webhook-Timestamp / X-Webhook-Signature")
    try:
        age = abs(time.time() - int(timestamp))
    except ValueError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid timestamp") from exc
    if age > settings.webhook_tolerance_s:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "stale webhook timestamp (possible replay)")
    if not hmac.compare_digest(sign(settings.webhook_secret, timestamp, body), signature):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid webhook signature")
    return True


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit: int, window_s: float = 60.0) -> None:
        now = time.monotonic()
        hits = self._hits[key]
        while hits and now - hits[0] > window_s:
            hits.popleft()
        if len(hits) >= limit:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "rate limit exceeded, try again in a minute")
        hits.append(now)

    def reset(self) -> None:
        self._hits.clear()


rate_limiter = RateLimiter()


async def inbound_rate_limit(request: Request) -> None:
    client = request.client.host if request.client else "unknown"
    rate_limiter.check(f"inbound:{client}", get_settings().rate_limit_per_minute)
