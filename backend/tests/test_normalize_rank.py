"""Normalization, de-duplication/conflicts and explicit ranking."""
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.agent.normalize import deduplicate, normalize_raw
from app.agent.ranking import check_spec, rank_products
from app.agent.tools.fx import FxService
from app.config import Settings
from app.schemas import SearchRequest, SpecRequirement
from tests.conftest import FX

NOW = datetime.now(timezone.utc)


def catalog_raw(sku, name, price, currency="USD", stock=5, days=1, brand="Lenovo", specs=None, rating=4.2):
    return {"source": "catalog", "source_id": sku, "name": name, "brand": brand, "category": "laptops",
            "price": price, "currency": currency, "stock": stock, "rating": rating, "specs": {"ram_gb": 16} if specs is None else specs,
            "url": f"http://localhost:8000/api/catalog/{sku}",
            "last_updated": (NOW - timedelta(days=days)).isoformat()}


def external_raw(pid, name, price, status="In Stock", brand="Lenovo"):
    return {"source": "dummyjson", "source_id": str(pid), "name": name, "brand": brand, "category": "laptops",
            "description": "", "price": price, "currency": "USD", "stock": 10, "availability_status": status,
            "rating": 4.0, "url": f"https://dummyjson.com/products/{pid}", "retrieved_at": NOW.isoformat()}


@pytest.fixture
async def fx(mock_sources):
    async with httpx.AsyncClient() as http:
        yield FxService(http, FX)


async def test_missing_price_is_flagged_never_invented(fx):
    rec, warnings = await normalize_raw(catalog_raw("X1", "Dell Inspiron", None), fx, "USD", 30)
    assert rec.price is None and rec.price_converted is None
    assert "price" in rec.missing_fields and warnings == []


async def test_stale_data_is_flagged(fx):
    rec, _ = await normalize_raw(catalog_raw("X2", "ThinkPad", 800, days=90), fx, "USD", 30)
    assert rec.is_stale
    fresh, _ = await normalize_raw(catalog_raw("X3", "ThinkPad", 800, days=2), fx, "USD", 30)
    assert not fresh.is_stale


async def test_currency_conversion_records_rate_and_source(fx):
    rec, _ = await normalize_raw(catalog_raw("X4", "Acer Nitro", 2999, currency="ILS"), fx, "USD", 30)
    assert rec.price == 2999 and rec.currency == "ILS"
    assert rec.price_converted == round(2999 / 3.3212, 2) and "Frankfurter" in rec.fx_source


async def test_fx_failure_marks_conversion_missing(mock_sources):
    async with httpx.AsyncClient() as http:
        fx = FxService(http, FX, fail=True)
        rec, warnings = await normalize_raw(catalog_raw("X5", "Acer", 2999, currency="ILS"), fx, "USD", 30)
    assert rec.price_converted is None and "price_converted" in rec.missing_fields and warnings


async def test_duplicates_merge_and_price_conflict_prefers_fresher_source(fx):
    stale_catalog, _ = await normalize_raw(catalog_raw("LAP-9", "Lenovo Yoga 920", 1300, days=60), fx, "USD", 30)
    live, _ = await normalize_raw(external_raw(81, "Lenovo Yoga 920", 1099.99), fx, "USD", 30)
    merged, merges = deduplicate([stale_catalog, live])
    assert len(merged) == 1 and merges
    m = merged[0]
    assert {s.source for s in m.sources} == {"catalog", "dummyjson"}
    conflict = next(c for c in m.conflicts if c.field == "price")
    assert {v["value"] for v in conflict.values} == {1300, 1099.99}
    assert m.price_converted == 1099.99 and not m.is_stale  # fresher live price wins


async def test_availability_conflict_takes_stock_from_the_same_source(fx):
    stale_catalog, _ = await normalize_raw(catalog_raw("PHN-7", "Samsung Galaxy S10", 349, stock=0, days=200,
                                                       brand="Samsung"), fx, "USD", 30)
    live, _ = await normalize_raw(external_raw(133, "Samsung Galaxy S10", 699.99, brand="Samsung"), fx, "USD", 30)
    m = deduplicate([stale_catalog, live])[0][0]
    assert {c.field for c in m.conflicts} == {"price", "availability"}
    assert m.availability == "in_stock" and m.stock == 10


async def test_different_models_are_not_merged(fx):
    a, _ = await normalize_raw(external_raw(1, "iPhone 13 Pro", 1099, brand="Apple"), fx, "USD", 30)
    b, _ = await normalize_raw(external_raw(2, "iPhone 13", 799, brand="Apple"), fx, "USD", 30)
    c, _ = await normalize_raw(external_raw(3, "iPhone X", 899, brand="Apple"), fx, "USD", 30)
    merged, _ = deduplicate([a, b, c])
    assert len(merged) == 3


async def test_ranking_applies_hard_constraints_and_explains_exclusions(fx):
    records = []
    for raw in [
        catalog_raw("A", "Lenovo Legion A", 950, specs={"ram_gb": 16}),
        catalog_raw("B", "Lenovo Legion B", 1200, specs={"ram_gb": 32}),   # over budget
        catalog_raw("C", "Lenovo Legion C", 700, specs={"ram_gb": 8}),     # spec unmet
        catalog_raw("D", "Lenovo Legion D", 650, specs={}),                # spec unknown -> kept, lower score
        catalog_raw("E", "Lenovo Legion E", 800, specs={"ram_gb": 16}, stock=0),
    ]:
        rec, _ = await normalize_raw(raw, fx, "USD", 30)
        records.append(rec)
    req = SearchRequest(raw_query="laptop under $1000 16GB", language="en", category="laptops",
                        budget_max=1000, currency="USD", specs=[SpecRequirement(name="ram_gb", value="16")])
    weights = Settings(_env_file=None).ranking_weights
    assert abs(sum(weights.values()) - 1.0) < 1e-9
    included, excluded = rank_products(records, req, weights)
    reasons = {p.source_id: p.exclusion_reason for p in excluded}
    assert reasons["B"].startswith("over budget") and reasons["C"].startswith("does not meet ram_gb")
    assert [p.source_id for p in included][0] == "A"
    assert [p.rank for p in included] == list(range(1, len(included) + 1))
    d = next(p for p in included if p.source_id == "D")
    assert d.spec_checks[0]["status"] == "unknown" and d.score < included[0].score
    e = next(p for p in included if p.source_id == "E")
    assert e.score_breakdown["availability"] == 0.0
    for p in included:
        assert set(p.score_breakdown) == set(weights)


def test_spec_checks():
    from app.schemas import ProductRecord
    p = ProductRecord(product_key="k", name="n", source="s", source_id="1", source_url="u", retrieved_at=NOW,
                      specs={"ram_gb": 16, "cpu": "Intel Core i7-1355U", "noise_cancelling": "yes"})
    assert check_spec(p, SpecRequirement(name="ram_gb", operator=">=", value="16"))["status"] == "met"
    assert check_spec(p, SpecRequirement(name="ram_gb", operator=">=", value="32"))["status"] == "unmet"
    assert check_spec(p, SpecRequirement(name="cpu", operator="contains", value="i7"))["status"] == "met"
    assert check_spec(p, SpecRequirement(name="noise_cancelling", operator="=", value="yes"))["status"] == "met"
    assert check_spec(p, SpecRequirement(name="storage_gb", operator=">=", value="512"))["status"] == "unknown"
