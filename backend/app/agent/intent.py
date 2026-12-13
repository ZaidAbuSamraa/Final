"""Natural-language request -> validated SearchRequest (LLM with rule-based fallback + cross-checks)."""
from __future__ import annotations

from pydantic import Field

from ..llm import CallRecorder, LLMError, LLMProvider, call_structured
from ..prompts import INTENT_PROMPT
from ..schemas import SearchRequest
from . import rules


class IntentOutput(SearchRequest):
    """What the model returns: a SearchRequest without the raw query (added by us)."""

    raw_query: str = Field("", max_length=500)


def _budget_grounded(value: float, numbers: list[float]) -> bool:
    for n in numbers:
        for factor in (1.0, 0.9, 1.1, 1000.0):
            if abs(value - n * factor) <= max(1.0, 0.01 * n * factor):
                return True
    return False


def cross_check(req: SearchRequest, query: str) -> SearchRequest:
    """Check the model's request against the query text.

    Budget numbers that do not appear in the query are discarded (the model must not invent a
    budget); a missing currency, brand or spec that the rule parser finds verbatim is filled in."""
    numbers = rules.standalone_numbers(query)
    for field in ("budget_min", "budget_max"):
        value = getattr(req, field)
        if value is not None and not _budget_grounded(value, numbers):
            setattr(req, field, None)
            req.ambiguities.append(f"{field} {value:g} was not found in the query and was discarded")
    if req.currency is None:
        detected = rules.detect_currency(query)
        if detected:
            req.currency = detected
    # Deterministic safety net: brands and specs the rule parser finds verbatim in the query
    # (e.g. ايفون -> Apple, عزل ضوضاء -> noise_cancelling) are added if the model missed them.
    def note(text: str) -> None:
        if len(req.assumptions) < 8:  # schema limit
            req.assumptions.append(text)

    if not req.brands:
        brands = rules.extract_brands(query)[:6]
        if brands:
            req.brands = brands
            note(f"brand {', '.join(brands)} inferred from the query by the rule parser")
    have = {sp.name for sp in req.specs}
    for sp in rules.extract_specs(query):
        if sp.name not in have and len(req.specs) < 8:
            req.specs.append(sp)
            note(f"spec {sp.name} {sp.operator} {sp.value} added by the rule parser")
    return req


async def extract_intent(
    provider: LLMProvider | None, query: str, recorder: CallRecorder, *, llm_fail: bool = False
) -> tuple[SearchRequest, str | None]:
    """Returns (request, error). On LLM failure the rule-based parser is used and error is set."""
    if provider is None:
        return rules.parse_request(query), "LLM provider not configured"
    try:
        out = await call_structured(
            provider, INTENT_PROMPT, {"query": query}, IntentOutput,
            purpose="intent", recorder=recorder, max_tokens=1024, fail=llm_fail,
        )
    except LLMError as exc:
        return rules.parse_request(query), f"intent LLM call failed: {exc}"
    data = out.model_dump()
    data["raw_query"] = query
    req = SearchRequest.model_validate(data)
    return cross_check(req, query), None
