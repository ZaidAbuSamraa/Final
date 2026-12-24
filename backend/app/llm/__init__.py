"""LLM factory + `call_structured`, the single entry point the pipeline uses to talk to a model.

`call_structured` renders a versioned prompt, calls the provider with bounded retries, validates the JSON against a
Pydantic model (one repair round shows the model its validation errors) and records telemetry for every attempt
(provider, model, prompt version, latency, tokens, estimated cost).
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from ..config import Settings, get_settings
from ..prompts import PromptTemplate
from .anthropic_provider import AnthropicProvider
from .base import ImageInput, LLMError, LLMNotConfigured, LLMProvider, LLMResult
from .mock import MockProvider
from .openai_compat import OpenAICompatibleProvider
from .pricing import estimate_cost_usd

T = TypeVar("T", bound=BaseModel)

__all__ = [
    "ImageInput", "LLMError", "LLMNotConfigured", "LLMProvider", "LLMResult", "MockProvider",
    "CallRecorder", "Providers", "build_provider", "build_providers", "call_structured",
]


def build_provider(settings: Settings, model: str) -> LLMProvider:
    s = settings
    if s.llm_provider == "anthropic":
        return AnthropicProvider(
            provider_name="anthropic", model=model, api_key=s.anthropic_api_key,
            effort=s.llm_effort, timeout_s=s.llm_timeout_s, max_retries=s.llm_max_retries,
            enable_fallbacks=s.anthropic_enable_fallbacks,
        )
    if s.llm_provider == "openai_compatible":
        return OpenAICompatibleProvider(
            provider_name="openai_compatible", model=model, base_url=s.openai_compat_base_url,
            api_key=s.openai_compat_api_key, timeout_s=s.llm_timeout_s, effort=s.llm_effort,
        )
    if s.llm_provider == "mock":
        return MockProvider(provider_name="mock", model="mock")
    raise ValueError(f"unknown LLM_PROVIDER {s.llm_provider!r}")


@dataclass
class Providers:
    """One provider per role. A text is always reviewed by the model that did not write it."""
    english: LLMProvider  # also analyses the brief
    arabic: LLMProvider  # also writes the bilingual plan
    vision: LLMProvider

    def writer(self, language: str) -> LLMProvider:
        return self.english if language == "en" else self.arabic

    def reviewer(self, language: str) -> LLMProvider:
        return self.arabic if language == "en" else self.english


def build_providers(settings: Settings | None = None) -> Providers:
    s = settings or get_settings()
    return Providers(english=build_provider(s, s.llm_model), arabic=build_provider(s, s.arabic_model or s.llm_model),
                     vision=build_provider(s, s.vision_model))


@dataclass
class CallRecorder:
    """Receives one record per model call. `sink` persists it at once, so calls survive a later failure."""

    records: list[dict[str, Any]] = field(default_factory=list)
    sink: Callable[[dict[str, Any]], None] | None = None

    def add(self, **record: Any) -> None:
        self.records.append(record)
        if self.sink:
            self.sink(record)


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
    images: list[ImageInput] | None = None,
    max_tokens: int = 2048,
    max_attempts: int = 3,
    backoff_s: float = 1.0,
    max_wait_s: float = 75.0,
    max_waits: int = 6,
    context: dict[str, Any] | None = None,
    fail: bool = False,
) -> T:
    """Return a validated `output_model` instance or raise LLMError. Never returns made-up content.

    `context` is passed to Pydantic validators (e.g. the platforms the brief asked for).
    `fail=True` simulates an outage (fault injection for demos/tests).
    """
    system, base_user = prompt.render(**variables)
    user = base_user
    last_error: LLMError | None = None
    attempt = waits = 0
    while attempt < max_attempts:
        attempt += 1
        record = {
            "purpose": purpose, "provider": provider.provider_name, "model": provider.model,
            "prompt_name": prompt.name, "prompt_version": prompt.version, "prompt_hash": prompt.hash,
            "ok": False, "error": None, "latency_ms": 0, "input_tokens": 0, "output_tokens": 0,
            "estimated_cost_usd": 0.0,
        }
        try:
            if fail:
                raise LLMError("simulated model outage (fault injection)", retryable=True)
            result = await provider.complete_json(
                system=system, user=user, schema=prompt.schema, schema_name=prompt.name, max_tokens=max_tokens,
                temperature=prompt.temperature, images=images,
            )
        except LLMError as exc:
            recorder.add(**{**record, "error": str(exc), "latency_ms": exc.latency_ms})
            last_error = exc
            if exc.retry_after_s is not None and exc.retryable:
                if exc.retry_after_s > max_wait_s:
                    raise LLMError(f"{exc}: provider quota resets in about {round(exc.retry_after_s / 60)} min",
                                   retryable=False, retry_after_s=exc.retry_after_s) from exc
                waits += 1
                if waits > max_waits:
                    break
                attempt -= 1  # a tokens-per-minute pause is not a failed attempt
                await asyncio.sleep(max(exc.retry_after_s + 0.5, backoff_s * 3 * waits))
                continue
            if not exc.retryable or attempt >= max_attempts:
                break
            if exc.truncated:
                max_tokens = int(max_tokens * 1.5)
            await asyncio.sleep(backoff_s * attempt)
            continue
        record.update(
            latency_ms=result.latency_ms, input_tokens=result.input_tokens, output_tokens=result.output_tokens,
            estimated_cost_usd=estimate_cost_usd(provider.model, result.input_tokens, result.output_tokens,
                                                 local=_is_local(provider)),
        )
        try:
            parsed = output_model.model_validate(result.data, context=context)
        except ValidationError as exc:
            errors = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:6])
            recorder.add(**{**record, "error": f"schema validation failed: {errors}"})
            last_error = LLMError(f"schema validation failed: {errors}", retryable=True)
            user = (base_user + "\n\nYour previous JSON was invalid. Errors: " + errors + "\nPrevious JSON: "
                    + json.dumps(result.data, ensure_ascii=False)[:2500] + "\nReturn a corrected, complete JSON object.")
            continue
        recorder.add(**{**record, "ok": True})
        return parsed
    assert last_error is not None
    raise last_error
