"""Claude via the official Anthropic Python SDK, using structured outputs (output_config.format)."""
from __future__ import annotations

import base64
import time
from dataclasses import dataclass
from typing import Any

import anthropic

from .base import ImageInput, LLMError, LLMNotConfigured, LLMProvider, LLMResult, parse_json_text

# Models that accept output_config.effort.
_EFFORT_PREFIXES = ("claude-opus", "claude-sonnet-5", "claude-fable", "claude-mythos")
# Models that support the server-side refusal fallback ("fallbacks": "default").
_FALLBACK_MODELS = {"claude-opus-5", "claude-fable-5-1"}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


@dataclass
class AnthropicProvider(LLMProvider):
    api_key: str = ""
    effort: str = "low"
    timeout_s: float = 60.0
    max_retries: int = 2
    enable_fallbacks: bool = True

    def __post_init__(self) -> None:
        self._client: anthropic.AsyncAnthropic | None = None

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def _get_client(self) -> anthropic.AsyncAnthropic:
        if not self.api_key:
            raise LLMNotConfigured("ANTHROPIC_API_KEY is not set")
        if self._client is None:
            # SDK-level retries cover 408/409/429/5xx and connection errors with backoff.
            self._client = anthropic.AsyncAnthropic(
                api_key=self.api_key, timeout=self.timeout_s, max_retries=self.max_retries
            )
        return self._client

    async def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], schema_name: str, max_tokens: int,
        temperature: float = 0.2, images: list[ImageInput] | None = None,
    ) -> LLMResult:  # temperature is not sent: current Claude models reject non-default sampling settings
        client = self._get_client()
        output_config: dict[str, Any] = {"format": {"type": "json_schema", "schema": schema}}
        if self.model.startswith(_EFFORT_PREFIXES):
            output_config["effort"] = self.effort
        content: Any = user
        if images:
            content = [{"type": "image", "source": {"type": "base64", "media_type": i.media_type,
                                                    "data": base64.b64encode(i.data).decode()}} for i in images]
            content.append({"type": "text", "text": user})
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": content}],
            "output_config": output_config,
        }
        started = time.perf_counter()
        try:
            if self.enable_fallbacks and self.model in _FALLBACK_MODELS:
                response = await client.beta.messages.create(
                    **kwargs, betas=[_FALLBACK_BETA], fallbacks="default"
                )
            else:
                response = await client.messages.create(**kwargs)
        except anthropic.AuthenticationError as exc:
            raise LLMError(f"authentication failed: {exc.message}", retryable=False) from exc
        except anthropic.PermissionDeniedError as exc:
            raise LLMError(f"permission denied: {exc.message}", retryable=False) from exc
        except anthropic.NotFoundError as exc:
            raise LLMError(f"model or endpoint not found: {exc.message}", retryable=False) from exc
        except anthropic.BadRequestError as exc:
            raise LLMError(f"bad request: {exc.message}", retryable=False) from exc
        except anthropic.RateLimitError as exc:
            raise LLMError("rate limited by provider", retryable=True) from exc
        except anthropic.APITimeoutError as exc:
            raise LLMError("provider request timed out", retryable=True) from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"provider error {exc.status_code}", retryable=exc.status_code >= 500) from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError("could not connect to provider", retryable=True) from exc
        latency_ms = int((time.perf_counter() - started) * 1000)

        if response.stop_reason == "refusal":
            raise LLMError("model declined the request", retryable=False, latency_ms=latency_ms)
        if response.stop_reason == "max_tokens":
            raise LLMError("model output was truncated (max_tokens)", retryable=True, latency_ms=latency_ms, truncated=True)
        text = next((b.text for b in response.content if b.type == "text"), "")
        data = parse_json_text(text)
        return LLMResult(
            data=data,
            text=text,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            latency_ms=latency_ms,
            provider=self.provider_name,
            model=self.model,
            served_by=getattr(response, "model", None),
        )
