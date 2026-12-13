"""Shared fixtures: isolated SQLite DB, seeded catalog, mocked HTTP sources, scripted LLM."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import httpx
import pytest
import respx

os.environ.setdefault("APP_ENV", "test")
os.environ["LLM_PROVIDER"] = "mock"
os.environ["APP_API_KEY"] = ""

from app import db  # noqa: E402
from app.config import Settings, get_settings  # noqa: E402
from app.llm import MockProvider  # noqa: E402
from app.seed import seed  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
DUMMYJSON = "https://dummyjson.com"
FX = "https://api.frankfurter.dev/v1"


@pytest.fixture(autouse=True)
def _isolated_db(tmp_path):
    db.reset_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    seed(reset=True)
    from app.agent.tools.fx import FxService
    FxService._shared_cache.clear()
    FxService._locks.clear()
    from app.security import rate_limiter
    rate_limiter.reset()
    get_settings.cache_clear()
    yield


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None, app_env="test", llm_provider="mock", app_api_key="", tool_timeout_s=2.0,
        tool_max_retries=2, tool_retry_backoff_s=0.0, agent_max_steps=8, agent_max_replans=2,
    )


def _dummy_products() -> list[dict]:
    return json.loads((FIXTURES / "dummyjson_products.json").read_text(encoding="utf-8"))["products"]


def _dummy_search(request: httpx.Request) -> httpx.Response:
    q = request.url.params.get("q", "").lower()
    terms = [t for t in re.findall(r"[a-z0-9]+", q)]
    found = [p for p in _dummy_products()
             if all(t in f"{p['title']} {p['description']} {p.get('brand', '')}".lower() for t in terms)]
    return httpx.Response(200, json={"products": found, "total": len(found), "skip": 0, "limit": 30})


def _dummy_category(request: httpx.Request) -> httpx.Response:
    slug = request.url.path.rsplit("/", 1)[-1]
    found = [p for p in _dummy_products() if p["category"] == slug]
    return httpx.Response(200, json={"products": found, "total": len(found), "skip": 0, "limit": 0})


@pytest.fixture
def mock_sources():
    """Mock DummyJSON + Frankfurter with realistic recorded payloads (no network in tests)."""
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{DUMMYJSON}/products/search", name="dj_search").mock(side_effect=_dummy_search)
        router.get(url__regex=rf"{re.escape(DUMMYJSON)}/products/category/.+", name="dj_category").mock(side_effect=_dummy_category)
        router.get(f"{FX}/latest", name="fx").mock(return_value=httpx.Response(
            200, json={"amount": 1.0, "base": "USD", "date": "2026-12-11",
                       "rates": {"EUR": 0.92421, "GBP": 0.79, "ILS": 3.3212, "TRY": 34.1}}))
        yield router


# --------------------------------------------------------------------------- #
# Scripted LLM
# --------------------------------------------------------------------------- #
def intent_for(query: str) -> dict:
    """A plausible LLM intent output built from the rule parser (keeps the mock realistic)."""
    from app.agent.rules import parse_request
    req = parse_request(query)
    data = req.model_dump(exclude={"raw_query"})
    data["assumptions"] = []
    return data


def plan_for(user: str) -> dict:
    req = json.loads(user.split("Structured request (validated):\n", 1)[1].split("\n\nSteps already", 1)[0])
    if "Mode: initial" not in user:
        return {"rationale": "enough data", "steps": [], "done": True}
    query = (req.get("keywords") or ["product"])[0]
    return {
        "rationale": "search both sources",
        "done": False,
        "steps": [
            {"tool": "search_catalog", "purpose": "catalog", "arguments": {
                "query": query, "category": req.get("category"), "max_price": req.get("budget_max"),
                "currency": req.get("currency"), "brand": None, "limit": 15, "amount": None,
                "from_currency": None, "to_currency": None, "product_keys": None}},
            {"tool": "search_external_products", "purpose": "external", "arguments": {
                "query": query, "category": req.get("category"), "max_price": None, "currency": None,
                "brand": None, "limit": 15, "amount": None, "from_currency": None, "to_currency": None,
                "product_keys": None}},
        ],
    }


def recommendation_for(user: str) -> dict:
    products = json.loads(user.split("<tool_data>\n", 1)[1].split("\n</tool_data>", 1)[0])
    top = products[0]
    return {
        "recommended_product_key": top["product_key"],
        "alternative_product_keys": [p["product_key"] for p in products[1:3]],
        "summary": f"{top['name']} ranks first.",
        "reasons": [{"text": "Highest overall score on the stated criteria.", "evidence_product_keys": [top["product_key"]]}],
        "caveats": [],
    }


@pytest.fixture
def llm() -> MockProvider:
    return MockProvider(provider_name="mock", model="mock", handlers={
        "intent_extraction": lambda s, u, n: intent_for(u.split("<user_query>\n", 1)[1].split("\n</user_query>")[0]),
        "agent_plan": lambda s, u, n: plan_for(u),
        "recommendation": lambda s, u, n: recommendation_for(u),
    })
