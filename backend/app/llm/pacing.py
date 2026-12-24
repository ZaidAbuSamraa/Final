"""Client-side pacing for the provider's per-minute limits.

Groq (and other OpenAI-compatible providers) report the remaining token budget in response headers and reserve
`max_tokens` for every request. Waiting before sending is better than sending a request that is certain to be rejected:
rejected requests cost time and count against the daily quota.

Some models also have an output-tokens-per-minute limit (OTPM) that is not in the headers, only in the text of the error.
A request whose expected output is above it can never succeed, however long we wait, so the limit is learned from the
first error; later requests are kept below it and spread over time.
"""
from __future__ import annotations

import asyncio
import re
import time
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field

_OTPM = re.compile(r"output tokens per minute.*?Limit (\d+).*?Requested (\d+)", re.S)
CHARS_PER_TOKEN = 2.5  # deliberately low: Arabic needs more tokens per character than English


@dataclass
class TokenPacer:
    limit: float = 0.0  # tokens per minute; 0 = the provider does not report a limit
    remaining: float = 0.0
    updated: float = field(default_factory=time.monotonic)
    out_limit: float = 0.0  # output tokens per minute; 0 = none seen
    out_ratio: float = 0.0  # expected output / max_tokens, as the provider estimates it
    out_used: deque[tuple[float, float]] = field(default_factory=deque)  # (time, output tokens) of the last minute

    def learn_output_limit(self, error_text: str, max_tokens: int) -> bool:
        """Read an OTPM limit from a 429 body. True if this request was too large to ever pass."""
        if not (m := _OTPM.search(error_text)):
            return False
        limit, requested = float(m[1]), float(m[2])
        self.out_limit, self.out_ratio = limit, max(self.out_ratio, requested / max(1, max_tokens))
        return requested > limit

    def cap(self, max_tokens: int) -> int:
        """The largest max_tokens the output limit accepts."""
        if not self.out_limit or not self.out_ratio:
            return max_tokens
        return min(max_tokens, int(self.out_limit * 0.95 / self.out_ratio))

    def used_output(self, tokens: int) -> None:
        self.out_used.append((time.monotonic(), tokens))

    def _output_wait_s(self, max_tokens: int) -> float:
        if not self.out_limit:
            return 0.0
        now = time.monotonic()
        while self.out_used and now - self.out_used[0][0] > 60:
            self.out_used.popleft()
        free = self.out_limit - max_tokens * self.out_ratio - sum(n for _, n in self.out_used)
        for at, n in self.out_used:
            if free >= 0:
                return 0.0
            free += n
            if free >= 0:
                return 61 - (now - at)
        return 0.0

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
        waited = max(self.wait_s(need), self._output_wait_s(max_tokens))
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
