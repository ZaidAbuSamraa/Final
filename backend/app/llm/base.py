"""Provider-agnostic LLM interface: every call returns JSON that matches a schema."""
from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ImageInput:
    """An image sent to a multimodal model (already validated, downscaled and stripped of EXIF)."""
    media_type: str
    data: bytes


@dataclass
class LLMResult:
    data: dict[str, Any]
    text: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    provider: str
    model: str
    served_by: str | None = None  # model that actually answered (e.g. after a server-side fallback)


class LLMError(Exception):
    """Raised for any provider failure. `retryable` drives the bounded-retry policy."""

    def __init__(self, message: str, *, retryable: bool = False, latency_ms: int = 0,
                 retry_after_s: float | None = None, truncated: bool = False):
        super().__init__(message)
        self.retryable = retryable
        self.latency_ms = latency_ms
        self.truncated = truncated  # the retry then gets more room
        self.retry_after_s = retry_after_s  # provider's Retry-After hint (rate limits), if any


class LLMNotConfigured(LLMError):
    def __init__(self, message: str = "LLM provider is not configured (missing API key)"):
        super().__init__(message, retryable=False)


@dataclass
class LLMProvider(ABC):
    provider_name: str
    model: str
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def configured(self) -> bool:
        return True

    @abstractmethod
    async def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], schema_name: str, max_tokens: int,
        temperature: float = 0.2, images: list[ImageInput] | None = None,
    ) -> LLMResult: ...


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def parse_json_text(text: str) -> dict[str, Any]:
    """Parse a JSON object from model text; tolerates ``` fences some providers add."""
    cleaned = _FENCE.sub("", text.strip()).strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            raise LLMError("model returned non-JSON output", retryable=True)
        try:
            data = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMError(f"model returned invalid JSON: {exc}", retryable=True) from exc
    if not isinstance(data, dict):
        raise LLMError("model returned JSON that is not an object", retryable=True)
    return data
