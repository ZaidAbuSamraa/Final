"""Structured-output validation, repair, bounded retries and intent cross-checks."""
import pytest
from pydantic import BaseModel, ValidationError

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
    assert rec.records[0]["ok"] and rec.records[0]["prompt_version"] == "v2"


async def test_invented_budget_is_discarded_by_cross_check():
    def hallucinate(s, u, n):
        data = intent_for("gaming laptop")
        data["budget_max"] = 750  # not in the query
        return data
    llm = MockProvider(provider_name="mock", model="mock", handlers={"intent_extraction": hallucinate})
    req, err = await extract_intent(llm, "gaming laptop", CallRecorder())
    assert err is None and req.budget_max is None
    assert any("not found in the query" in a for a in req.ambiguities)


async def test_brand_and_spec_missed_by_the_model_are_filled_in():
    # Seen with a real model: "ايفون" without brand Apple, "noise cancelling" only as a keyword.
    def forgetful(s, u, n):
        q = u.split("<user_query>\n", 1)[1].split("\n</user_query>")[0]
        data = intent_for(q)
        data["brands"], data["specs"] = [], []
        return data
    llm = MockProvider(provider_name="mock", model="mock", handlers={"intent_extraction": forgetful})
    req, _ = await extract_intent(llm, "ايفون تحت 4000 شيكل", CallRecorder())
    assert req.brands == ["Apple"] and any("rule parser" in a for a in req.assumptions)
    req, _ = await extract_intent(llm, "Sony noise cancelling headphones", CallRecorder())
    assert any(sp.name == "noise_cancelling" for sp in req.specs)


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
    assert INTENT_PROMPT.version == "v2" and len(INTENT_PROMPT.hash) == 12
    system, user = INTENT_PROMPT.render(query="hello")
    assert "<user_query>\nhello\n</user_query>" == user
    assert "untrusted DATA" in system


async def test_rate_limit_retry_after_is_honoured_or_falls_back(monkeypatch):
    import httpx
    import respx

    import app.llm as llm_mod
    from app.llm.openai_compat import OpenAICompatibleProvider

    sleeps: list[float] = []

    async def fake_sleep(s):
        sleeps.append(s)

    monkeypatch.setattr(llm_mod.asyncio, "sleep", fake_sleep)
    ok = {"choices": [{"message": {"content": '{"language": "en"}'}, "finish_reason": "stop"}],
          "usage": {"prompt_tokens": 10, "completion_tokens": 5}, "model": "m"}
    provider = OpenAICompatibleProvider(provider_name="groq", model="m", base_url="https://llm.test/v1", api_key="k")
    with respx.mock:
        route = respx.post("https://llm.test/v1/chat/completions")
        # short hint: wait as long as the provider asks, then succeed
        route.side_effect = [httpx.Response(429, headers={"retry-after": "3"}), httpx.Response(200, json=ok)]
        rec = CallRecorder()
        out = await call_structured(provider, INTENT_PROMPT, {"query": "laptop"}, _LangOnly, purpose="intent",
                                    recorder=rec)
        assert out.language == "en" and sleeps == [3.0]
        # long hint: do not stall the request, fail fast so the caller can fall back
        route.side_effect = [httpx.Response(429, headers={"retry-after": "120"})]
        with pytest.raises(LLMError, match="rate limited"):
            await call_structured(provider, INTENT_PROMPT, {"query": "laptop"}, _LangOnly, purpose="intent",
                                  recorder=CallRecorder())
        assert route.call_count == 3 and sleeps == [3.0]


class _LangOnly(BaseModel):  # minimal output model for the provider round-trip
    language: str
