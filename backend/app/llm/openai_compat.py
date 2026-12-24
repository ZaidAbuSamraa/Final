"""Any OpenAI-compatible chat-completions endpoint: Google Gemini (free tier), Groq,
OpenRouter or a local Ollama server. Uses JSON-schema response_format when supported and
falls back to json_object mode (schema embedded in the prompt) when the endpoint rejects it."""
from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass
from typing import Any

import httpx

from .base import ImageInput, LLMError, LLMNotConfigured, LLMProvider, LLMResult, parse_json_text
from .pacing import duration_s, pacer_for
from .pricing import LOCAL_PROVIDER_HINTS


def _retry_after(value: str | None) -> float | None:
    try:
        return max(0.0, float(value)) if value else None
    except ValueError:  # HTTP-date form is not used by these providers
        return None


@dataclass
class OpenAICompatibleProvider(LLMProvider):
    base_url: str = ""
    api_key: str = ""
    timeout_s: float = 60.0
    effort: str = "low"

    def __post_init__(self) -> None:
        self._schema_mode_supported = True

    @property
    def is_local(self) -> bool:
        return any(h in self.base_url for h in LOCAL_PROVIDER_HINTS)

    @property
    def configured(self) -> bool:
        return bool(self.base_url) and (bool(self.api_key) or self.is_local)

    async def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], schema_name: str, max_tokens: int,
        temperature: float = 0.2, images: list[ImageInput] | None = None,
    ) -> LLMResult:
        if not self.configured:
            raise LLMNotConfigured("OPENAI_COMPAT_API_KEY / OPENAI_COMPAT_BASE_URL are not set")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        content: Any = user
        if images:
            content = [{"type": "text", "text": user}] + [
                {"type": "image_url",
                 "image_url": {"url": f"data:{i.media_type};base64,{base64.b64encode(i.data).decode()}"}}
                for i in images]
        pacer = pacer_for(self.base_url, self.model)
        wanted, max_tokens = max_tokens, pacer.cap(max_tokens)
        body: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
        }
        if "gpt-oss" in self.model:
            body["reasoning_effort"] = self.effort  # keeps reasoning tokens (billed as output) low
        if self._schema_mode_supported:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "schema": schema, "strict": True},
            }
        else:
            body["response_format"] = {"type": "json_object"}
            body["messages"][0]["content"] = (
                system + "\n\nRespond with ONE JSON object that validates against this JSON schema:\n"
                + json.dumps(schema, ensure_ascii=False)
            )

        url = self.base_url.rstrip("/") + "/chat/completions"
        await pacer.reserve(len(system) + len(user), max_tokens)
        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=self.timeout_s) as client:
                resp = await client.post(url, headers=headers, json=body)
        except httpx.TimeoutException as exc:
            raise LLMError("provider request timed out", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"could not connect to provider: {type(exc).__name__}", retryable=True) from exc
        latency_ms = int((time.perf_counter() - started) * 1000)
        pacer.observe(resp.headers)

        if resp.status_code == 400 and self._schema_mode_supported and "response_format" in resp.text:
            # Endpoint does not support json_schema: switch mode once and retry.
            self._schema_mode_supported = False
            return await self.complete_json(
                system=system, user=user, schema=schema, schema_name=schema_name, max_tokens=max_tokens,
                temperature=temperature, images=images,
            )
        if resp.status_code in (401, 403):
            raise LLMError("authentication failed", retryable=False, latency_ms=latency_ms)
        if resp.status_code == 429:
            wait = _retry_after(resp.headers.get("retry-after"))
            if resp.headers.get("x-ratelimit-remaining-requests") == "0":  # the daily quota, not a short pause
                wait = max(wait or 0, duration_s(resp.headers.get("x-ratelimit-reset-requests")) or 0) or wait
                raise LLMError("rate limited by provider (daily request quota used up)", retryable=True,
                               latency_ms=latency_ms, retry_after_s=wait)
            if pacer.learn_output_limit(resp.text):
                wait = 0.0  # waiting would not help: the next try asks for less output
            raise LLMError("rate limited by provider", retryable=True, latency_ms=latency_ms, retry_after_s=wait)
        if resp.status_code == 413:
            raise LLMError("request is larger than the provider's per-minute token limit", retryable=False,
                           latency_ms=latency_ms)
        if resp.status_code == 400 and "json_validate_failed" in resp.text:
            raise LLMError("model output did not match the JSON schema", retryable=True, latency_ms=latency_ms)
        if resp.status_code >= 500:
            raise LLMError(f"provider error {resp.status_code}", retryable=True, latency_ms=latency_ms)
        if resp.status_code >= 400:
            raise LLMError(f"provider rejected request ({resp.status_code})", retryable=False, latency_ms=latency_ms)

        payload = resp.json()
        try:
            choice = payload["choices"][0]
            text = choice["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("unexpected provider response shape", retryable=True) from exc
        pacer.used_output(int((payload.get("usage") or {}).get("completion_tokens") or 0))
        if choice.get("finish_reason") == "length":
            # At the provider's cap a retry would be cut again: the caller has to ask for less (see Pipeline).
            raise LLMError("model output was truncated (max_tokens)", retryable=max_tokens == wanted, latency_ms=latency_ms,
                           truncated=True)
        usage = payload.get("usage") or {}
        return LLMResult(
            data=parse_json_text(text),
            text=text,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            latency_ms=latency_ms,
            provider=self.provider_name,
            model=self.model,
            served_by=payload.get("model"),
        )
