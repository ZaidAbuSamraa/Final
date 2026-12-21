"""Estimated list prices (USD per 1M tokens). Used only for cost *estimates* in telemetry.

Free tiers (e.g. Gemini free tier) and local models (Ollama) cost $0 in practice; the table
reports the public pay-as-you-go price so the estimate is conservative. Unknown models -> None.
"""
from __future__ import annotations

PRICES_PER_MTOK: dict[str, tuple[float, float]] = {
    # Anthropic
    "claude-opus-5-5": (4.00, 20.00),
    "claude-opus-5": (5.00, 25.00),
    "claude-opus-4-8": (5.00, 25.00),
    "claude-sonnet-5": (2.00, 10.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-haiku-4-5": (1.00, 5.00),
    "claude-fable-5-1": (10.00, 50.00),
    # Google (OpenAI-compatible endpoint)
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.0-flash": (0.10, 0.40),
    # Groq on-demand (free tier costs $0). Reported Dec 2026, not checked on groq.com/pricing;
    # earlier listings were $0.15 / $0.60-0.75, so the newest (higher) figure is used.
    "openai/gpt-oss-120b": (0.33, 0.71),
}

LOCAL_PROVIDER_HINTS = ("localhost", "127.0.0.1", "ollama")


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int, *, local: bool = False) -> float | None:
    if local:
        return 0.0
    price = PRICES_PER_MTOK.get(model)
    if price is None:
        return None
    return round(input_tokens / 1_000_000 * price[0] + output_tokens / 1_000_000 * price[1], 6)
