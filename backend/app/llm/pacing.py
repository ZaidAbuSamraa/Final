"""Client-side pacing for tokens-per-minute limits.

Groq (and other OpenAI-compatible providers) report the remaining token budget in response headers and reserve
`max_tokens` for every request. Waiting before sending is better than sending a request that is certain to be rejected:
rejected requests cost time and count against the daily quota.
"""
from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass, field

CHARS_PER_TOKEN = 2.5  # deliberately low: Arabic needs more tokens per character than English


@dataclass
class TokenPacer:
    limit: float = 0.0  # tokens per minute; 0 = the provider does not report a limit
    remaining: float = 0.0
    updated: float = field(default_factory=time.monotonic)

    def observe(self, headers: Mapping[str, str]) -> None:
        try:
            limit = float(headers["x-ratelimit-limit-tokens"])
            remaining = float(headers["x-ratelimit-remaining-tokens"])
        except (KeyError, ValueError):
            return
        self.limit, self.remaining, self.updated = limit, remaining, time.monotonic()

    def wait_s(self, need: float) -> float:
        """Seconds until `need` tokens are available (the budget refills evenly over a minute)."""
        if self.limit <= 0:
            return 0.0
        rate = self.limit / 60
        available = min(self.limit, self.remaining + (time.monotonic() - self.updated) * rate)
        return max(0.0, min(65.0, (min(need, self.limit) - available) / rate))

    async def reserve(self, prompt_chars: int, max_tokens: int) -> float:
        need = prompt_chars / CHARS_PER_TOKEN + max_tokens
        waited = self.wait_s(need)
        if waited > 0:
            await asyncio.sleep(waited)
        if self.limit > 0:  # count the reservation until the next response reports the real budget
            now = time.monotonic()
            available = min(self.limit, self.remaining + (now - self.updated) * self.limit / 60)
            self.remaining, self.updated = max(0.0, available - need), now
        return waited


_pacers: dict[tuple[str, str], TokenPacer] = {}


def pacer_for(base_url: str, model: str) -> TokenPacer:
    """Limits are per model, so roles that use the same model share one budget."""
    return _pacers.setdefault((base_url, model), TokenPacer())


_DURATION = re.compile(r"(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m(?!s))?(?:(\d+(?:\.\d+)?)s)?$")


def duration_s(value: str | None) -> float | None:
    """'14m24s' -> 864.0"""
    m = _DURATION.match(value or "")
    if not m or not any(m.groups()):
        return None
    h, mi, s = (float(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s
