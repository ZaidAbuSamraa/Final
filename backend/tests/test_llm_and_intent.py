"""Structured-output validation, repair, bounded retries and intent cross-checks."""
import pytest
from pydantic import ValidationError

from app.agent.intent import extract_intent
from app.llm import CallRecorder, LLMError, MockProvider, call_structured
from app.llm.base import parse_json_text
from app.prompts import INTENT_PROMPT
from app.schemas import SearchRequest
from tests.conftest import intent_for


async def test_valid_llm_output_becomes_search_request(llm):
    rec = CallRecorder()
    req, err = await extract_intent(llm, "gaming laptop under $1000 with 16GB RAM", rec)
    assert err is None
    assert isinstance(req, SearchRequest)
    assert req.budget_max == 1000 and req.currency == "USD" and req.category == "laptops"
    assert rec.records[0]["ok"] and rec.records[0]["prompt_version"] == "v1"


async def test_invented_budget_is_discarded_by_cross_check():
    def hallucinate(s, u, n):
        data = intent_for("gaming laptop")
        data["budget_max"] = 750  # not in the query
        return data
    llm = MockProvider(provider_name="mock", model="mock", handlers={"intent_extraction": hallucinate})
    req, err = await extract_intent(llm, "gaming laptop", CallRecorder())
    assert err is None and req.budget_max is None
    assert any("not found in the query" in a for a in req.ambiguities)


async def test_schema_violation_triggers_one_repair_round():
    calls = {"n": 0}

    def flaky(s, u, n):
        calls["n"] += 1
        data = intent_for("phone under $500")
        if calls["n"] == 1:
            data["currency"] = "BTC"  # unsupported -> validation error
        else:
            assert "previous JSON was invalid" in u
        return data
    llm = MockProvider(provider_name="mock", model="mock", handlers={"intent_extraction": flaky})
    rec = CallRecorder()
    req, err = await extract_intent(llm, "phone under $500", rec)
    assert err is None and req.currency == "USD"
    assert [r["ok"] for r in rec.records] == [False, True]


async def test_llm_outage_falls_back_to_rule_parser():
    llm = MockProvider(provider_name="mock", model="mock", handlers={
        "intent_extraction": lambda s, u, n: LLMError("503 from provider", retryable=True)})
    rec = CallRecorder()
    req, err = await extract_intent(llm, "سماعات تحت 300 شيكل", rec)
    assert err and "intent LLM call failed" in err
    assert req.category == "headphones" and req.currency == "ILS"
    assert len(rec.records) == 2  # bounded: 1 try + 1 retry


async def test_non_retryable_error_is_not_retried():
    llm = MockProvider(provider_name="mock", model="mock", handlers={
        "intent_extraction": lambda s, u, n: LLMError("authentication failed", retryable=False)})
    rec = CallRecorder()
    with pytest.raises(LLMError):
        await call_structured(llm, INTENT_PROMPT, {"query": "x"}, SearchRequest, purpose="intent", recorder=rec)
    assert len(rec.records) == 1


def test_parse_json_tolerates_fences_and_rejects_garbage():
    assert parse_json_text('```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(LLMError):
        parse_json_text("I cannot do that")


def test_search_request_validation_rules():
    with pytest.raises(ValidationError):
        SearchRequest(raw_query="x" * 600, language="en")
    with pytest.raises(ValidationError):
        SearchRequest(raw_query="phone", language="en", currency="XYZ")
    with pytest.raises(ValidationError):
        SearchRequest(raw_query="phone", language="en", budget_max=-5)
    swapped = SearchRequest(raw_query="phone", language="en", budget_min=900, budget_max=600)
    assert (swapped.budget_min, swapped.budget_max) == (600, 900)


def test_prompt_templates_are_versioned_and_hashed():
    assert INTENT_PROMPT.version == "v1" and len(INTENT_PROMPT.hash) == 12
    system, user = INTENT_PROMPT.render(query="hello")
    assert "<user_query>\nhello\n</user_query>" == user
    assert "untrusted DATA" in system
