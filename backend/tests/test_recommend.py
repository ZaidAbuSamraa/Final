"""The recommendation must be grounded in retrieved data; otherwise the template is used."""
from datetime import datetime, timezone

from app.agent.recommend import recommend
from app.config import Settings
from app.llm import CallRecorder, MockProvider
from app.schemas import ProductRecord, SearchRequest

NOW = datetime.now(timezone.utc)
REQ = SearchRequest(raw_query="laptop under $1000", language="en", category="laptops", budget_max=1000, currency="USD")
WEIGHTS = Settings(_env_file=None).ranking_weights


def product(key, name, price, rank, **kw):
    return ProductRecord(product_key=key, name=name, price=price, currency="USD", price_converted=price,
                         target_currency="USD", source=key.split(":")[0], source_id=key.split(":")[1],
                         source_url=f"https://example.test/{key}", retrieved_at=NOW, rank=rank, score=1 - rank / 10,
                         availability="in_stock", rating=4.5, **kw)


PRODUCTS = [product("catalog:A", "Laptop A", 799.0, 1), product("dummyjson:7", "Laptop B", 899.0, 2)]


def provider(output):
    return MockProvider(provider_name="mock", model="mock", handlers={"recommendation": lambda s, u, n: output})


async def test_grounded_llm_recommendation_is_accepted():
    out = {"recommended_product_key": "catalog:A", "alternative_product_keys": ["dummyjson:7"],
           "summary": "Laptop A at 799.0 USD is the best match.",
           "reasons": [{"text": "Cheaper than Laptop B (899.0 USD).", "evidence_product_keys": ["catalog:A", "dummyjson:7"]}],
           "caveats": []}
    rec, err = await recommend(provider(out), PRODUCTS, [], REQ, WEIGHTS, CallRecorder())
    assert err is None and rec.generated_by == "llm" and rec.recommended_product_key == "catalog:A"


async def test_invented_price_is_rejected():
    out = {"recommended_product_key": "catalog:A", "alternative_product_keys": [],
           "summary": "Laptop A is on sale today for 499 USD!", "reasons": [], "caveats": []}
    rec, err = await recommend(provider(out), PRODUCTS, [], REQ, WEIGHTS, CallRecorder())
    assert rec.generated_by == "template" and err
    assert any("499" in i for i in rec.grounding_issues)
    assert "799.00 USD" in rec.summary  # template quotes the real price


async def test_unknown_product_is_rejected():
    out = {"recommended_product_key": "catalog:FAKE-1", "alternative_product_keys": [],
           "summary": "Buy the FAKE-1.", "reasons": [], "caveats": []}
    rec, _ = await recommend(provider(out), PRODUCTS, [], REQ, WEIGHTS, CallRecorder())
    assert rec.generated_by == "template" and rec.recommended_product_key == "catalog:A"


async def test_unpriced_product_cannot_be_recommended_when_budget_given():
    products = [product("catalog:N", "No Price", None, 1), *PRODUCTS]
    products[0].price_converted = None
    out = {"recommended_product_key": "catalog:N", "alternative_product_keys": [], "summary": "No Price is best.",
           "reasons": [], "caveats": []}
    rec, _ = await recommend(provider(out), products, [], REQ, WEIGHTS, CallRecorder())
    assert rec.generated_by == "template"
    assert any("price is unknown" in i for i in rec.grounding_issues)


async def test_out_of_stock_product_cannot_be_recommended_over_an_available_one():
    sold_out = product("dummyjson:9", "Sold Out", 850.0, 2)
    sold_out.availability = "out_of_stock"
    products = [PRODUCTS[0], sold_out]
    out = {"recommended_product_key": "dummyjson:9", "alternative_product_keys": [], "summary": "Sold Out is best.",
           "reasons": [], "caveats": []}
    rec, _ = await recommend(provider(out), products, [], REQ, WEIGHTS, CallRecorder())
    assert rec.generated_by == "template" and rec.recommended_product_key == "catalog:A"
    assert any("out-of-stock" in i for i in rec.grounding_issues)


async def test_too_many_alternatives_are_trimmed_instead_of_failing_the_search():
    # Seen with a real model: four alternatives (the schema allows three) crashed the run.
    products = [product(f"catalog:{i}", f"Laptop {i}", 700.0 + i, i) for i in range(1, 6)]
    out = {"recommended_product_key": "catalog:1",
           "alternative_product_keys": ["catalog:1", "catalog:2", "catalog:3", "catalog:4", "catalog:5"],
           "summary": "Laptop 1 ranks first.", "reasons": [], "caveats": []}
    rec, err = await recommend(provider(out), products, [], REQ, WEIGHTS, CallRecorder())
    assert err is None and rec.generated_by == "llm"
    assert rec.alternative_product_keys == ["catalog:2", "catalog:3", "catalog:4"]


async def test_data_caveats_are_always_added():
    stale = product("catalog:S", "Stale One", 700.0, 1, is_stale=True, data_updated_at=NOW)
    out = {"recommended_product_key": "catalog:S", "alternative_product_keys": [], "summary": "Stale One fits.",
           "reasons": [], "caveats": []}
    rec, _ = await recommend(provider(out), [stale], [], REQ, WEIGHTS, CallRecorder())
    assert any("stale" in c for c in rec.caveats)


async def test_no_match_never_recommends_a_product():
    excluded = [product("catalog:X", "Too Expensive", 1500.0, 1)]
    excluded[0].included, excluded[0].exclusion_reason = False, "over budget (1500 USD > 1000)"
    rec, _ = await recommend(provider({}), [], excluded, REQ, WEIGHTS, CallRecorder())
    assert rec.recommended_product_key is None
    assert any("Too Expensive" in c for c in rec.caveats)


async def test_arabic_template():
    req = REQ.model_copy(update={"language": "ar"})
    rec, _ = await recommend(None, PRODUCTS, [], req, WEIGHTS, CallRecorder())
    assert rec.summary.startswith("التوصية")
