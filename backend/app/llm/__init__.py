"""LLM factory + `call_structured`, the single entry point the agent uses to talk to a model.

`call_structured` renders a versioned prompt, calls the provider with bounded retries,
validates the JSON against a Pydantic model (one repair round with the validation errors),
and records telemetry (provider, model, prompt version, latency, tokens, estimated cost).
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from ..config import Settings, get_settings
from ..prompts import PromptTemplate
from .anthropic_provider import AnthropicProvider
from .base import LLMError, LLMNotConfigured, LLMProvider, LLMResult
from .mock import MockProvider
from .openai_compat import OpenAICompatibleProvider
from .pricing import estimate_cost_usd

T = TypeVar("T", bound=BaseModel)

# Longest provider Retry-After hint we will honour inside one request before falling back.
MAX_RETRY_AFTER_S = 15.0

__all__ = [
    "LLMError", "LLMNotConfigured", "LLMProvider", "LLMResult", "MockProvider",
    "CallRecorder", "build_provider", "call_structured",
]


def build_provider(settings: Settings | None = None) -> LLMProvider:
    s = settings or get_settings()
    if s.llm_provider == "anthropic":
        return AnthropicProvider(
            provider_name="anthropic", model=s.llm_model, api_key=s.anthropic_api_key,
            effort=s.llm_effort, timeout_s=s.llm_timeout_s, max_retries=s.llm_max_retries,
            enable_fallbacks=s.anthropic_enable_fallbacks,
        )
    if s.llm_provider == "openai_compatible":
        return OpenAICompatibleProvider(
            provider_name="openai_compatible", model=s.llm_model,
            base_url=s.openai_compat_base_url, api_key=s.openai_compat_api_key, timeout_s=s.llm_timeout_s,
        )
    if s.llm_provider == "mock":
        return MockProvider(provider_name="mock", model="mock")
    raise ValueError(f"unknown LLM_PROVIDER {s.llm_provider!r}")


@dataclass
class CallRecorder:
    """Collects one record per model call for persistence and the UI usage panel."""

    records: list[dict[str, Any]] = field(default_factory=list)

    def add(self, **record: Any) -> None:
        self.records.append(record)

    @property
    def totals(self) -> dict[str, Any]:
        costs = [r["estimated_cost_usd"] for r in self.records]
        return {
            "calls": len(self.records),
            "input_tokens": sum(r["input_tokens"] for r in self.records),
            "output_tokens": sum(r["output_tokens"] for r in self.records),
            "estimated_cost_usd": None if any(c is None for c in costs) else round(sum(costs), 6),
            "latency_ms": sum(r["latency_ms"] for r in self.records),
        }


def _is_local(provider: LLMProvider) -> bool:
    return isinstance(provider, OpenAICompatibleProvider) and provider.is_local


async def call_structured(
    provider: LLMProvider,
    prompt: PromptTemplate,
    variables: dict[str, Any],
    output_model: type[T],
    *,
    purpose: str,
    recorder: CallRecorder,
    max_tokens: int = 2048,
    max_attempts: int = 2,
    fail: bool = False,
) -> T:
    """Return a validated `output_model` instance or raise LLMError.

    `fail=True` simulates an outage (fault injection for demos/tests).
    """
    system, user = prompt.render(**variables)
    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        record = {
            "purpose": purpose, "provider": provider.provider_name, "model": provider.model,
            "prompt_name": prompt.name, "prompt_version": prompt.version, "prompt_hash": prompt.hash,
            "ok": False, "error": None, "latency_ms": 0, "input_tokens": 0, "output_tokens": 0,
            "estimated_cost_usd": 0.0,
        }
        try:
            if fail:
                raise LLMError("simulated LLM outage (fault injection)", retryable=False)
            result = await provider.complete_json(
                system=system, user=user, schema=prompt.schema, schema_name=prompt.name, max_tokens=max_tokens
            )
            record.update(
                latency_ms=result.latency_ms, input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                estimated_cost_usd=estimate_cost_usd(
                    provider.model, result.input_tokens, result.output_tokens, local=_is_local(provider)
                ),
            )
            try:
                parsed = output_model.model_validate(result.data)
            except ValidationError as exc:
                errors = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:6])
                record["error"] = f"schema validation failed: {errors}"
                recorder.add(**record)
                last_error = LLMError(record["error"], retryable=True)
                # Repair round: show the model its own output and the validation errors.
                user = (
                    prompt.render(**variables)[1]
                    + "\n\nYour previous JSON was invalid. Errors: " + errors
                    + "\nPrevious JSON: " + json.dumps(result.data, ensure_ascii=False)[:2000]
                    + "\nReturn a corrected JSON object."
                )
                continue
            record["ok"] = True
            recorder.add(**record)
            return parsed
        except LLMError as exc:
            record["error"] = str(exc)
            record["latency_ms"] = exc.latency_ms
            recorder.add(**record)
            last_error = exc
            if not exc.retryable or attempt == max_attempts:
                break
            delay = 0.5 * attempt
            if exc.retry_after_s is not None:
                if exc.retry_after_s > MAX_RETRY_AFTER_S:
                    break  # waiting that long would stall the request; fall back instead
                delay = max(delay, exc.retry_after_s)
            await asyncio.sleep(delay)
    assert last_error is not None
    raise last_error if isinstance(last_error, LLMError) else LLMError(str(last_error))
