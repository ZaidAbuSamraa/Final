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
    """Reject budget numbers that do not appear in the query (the model must not invent a budget)."""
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
