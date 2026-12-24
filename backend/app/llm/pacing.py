"""Client-side pacing for the provider's per-minute limits.

Groq (and other OpenAI-compatible providers) report the remaining token budget in response headers and reserve
`max_tokens` for every request. Waiting before sending is better than sending a request that is certain to be rejected:
rejected requests cost time and count against the daily quota.

Some models also have an output-tokens-per-minute limit (OTPM) that is not in the headers, only in the text of a 429.
Measured on Groq (24 December 2026): the counter drains evenly over a minute, and the size of a new request is estimated
from our recent answers, not from max_tokens. When that estimate is above the limit, waiting never helps. So the limit is
learned from the first error, and from then on every request asks for less than one minute's worth of output.
"""
from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass, field

_OTPM = re.compile(r"output tokens per minute.*?Limit (\d+)(?:, Used (\d+))?, Requested (\d+)", re.S)
CHARS_PER_TOKEN = 2.5  # deliberately low: Arabic needs more tokens per character than English


@dataclass
class TokenPacer:
    limit: float = 0.0  # tokens per minute; 0 = the provider does not report a limit
    remaining: float = 0.0
    updated: float = field(default_factory=time.monotonic)
    out_limit: float = 0.0  # output tokens per minute; 0 = none seen
    out_expected: float = 0.0  # what the provider expects the next answer to use
    out_used: float = 0.0
    out_updated: float = field(default_factory=time.monotonic)

    def learn_output_limit(self, error_text: str) -> bool:
        """Read an OTPM limit from a 429 body. True if the request was too large to ever pass."""
        if not (m := _OTPM.search(error_text)):
            return False
        self.out_limit, self.out_expected = float(m[1]), float(m[3])
        self.out_used, self.out_updated = float(m[2] or 0), time.monotonic()
        return self.out_expected > self.out_limit

    def cap(self, max_tokens: int) -> int:
        return min(max_tokens, int(self.out_limit * 0.95)) if self.out_limit else max_tokens

    def used_output(self, tokens: int) -> None:
        self.out_used, self.out_updated = self._output_now() + tokens, time.monotonic()

    def _output_now(self) -> float:
        return max(0.0, self.out_used - (time.monotonic() - self.out_updated) * self.out_limit / 60)

    def _output_wait_s(self, max_tokens: int) -> float:
        if not self.out_limit:
            return 0.0
        need = min(max_tokens, self.out_expected)
        return min(90.0, max(0.0, self._output_now() + need - self.out_limit) / (self.out_limit / 60) + 1)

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
