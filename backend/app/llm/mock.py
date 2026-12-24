"""Scripted provider for automated tests only (never used for real inference)."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .base import ImageInput, LLMError, LLMProvider, LLMResult

Handler = Callable[[str, str, str], dict[str, Any] | Exception]


@dataclass
class MockProvider(LLMProvider):
    """`handlers` maps schema_name -> fn(system, user, schema_name) returning a dict or an Exception."""

    handlers: dict[str, Handler] = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)

    async def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], schema_name: str, max_tokens: int,
        temperature: float = 0.2, images: list[ImageInput] | None = None,
    ) -> LLMResult:
        self.calls.append({"schema_name": schema_name, "system": system, "user": user, "images": len(images or [])})
        handler = self.handlers.get(schema_name)
        if handler is None:
            raise LLMError(f"mock has no handler for {schema_name}", retryable=False)
        result = handler(system, user, schema_name)
        if isinstance(result, Exception):
            raise result
        return LLMResult(
            data=result, text="", input_tokens=100, output_tokens=50, latency_ms=1,
            provider=self.provider_name, model=self.model,
        )
