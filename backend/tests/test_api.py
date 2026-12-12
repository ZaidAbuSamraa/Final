"""HTTP API: validation, auth, persistence, history filters, export, rate limiting."""
import csv
import io

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


@pytest.fixture
def client(llm, mock_sources, monkeypatch):
    with TestClient(app) as c:
        app.state.provider = llm
        yield c


def post(client, query, **kw):
    return client.post("/api/searches", json={"query": query, **kw})


def test_health_has_no_secrets(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok" and "api_key" not in str(body).lower().replace("auth_required", "")


def test_search_is_persisted_and_retrievable(client):
    r = post(client, "gaming laptop under $1000 with 16GB RAM")
    assert r.status_code == 201
    created = r.json()
    assert created["status"] == "completed" and len(created["products"]) >= 3
    assert created["usage"]["calls"] == 3
    detail = client.get(f"/api/searches/{created['id']}").json()
    assert detail["recommendation"] == created["recommendation"]
    assert [s["name"] for s in detail["trace"]] == [s["name"] for s in created["trace"]]
    assert detail["llm"]["calls"][0]["prompt"].startswith("intent_extraction@v1#")


def test_history_filters(client):
    post(client, "gaming laptop under $1000")
    post(client, "بدي جوال سامسونج بحدود 500 دولار")
    post(client, "something nice for my mom")
    all_items = client.get("/api/searches").json()
    assert all_items["total"] == 3
    assert client.get("/api/searches", params={"language": "ar"}).json()["total"] == 1
    assert client.get("/api/searches", params={"status": "needs_clarification"}).json()["total"] == 1
    assert client.get("/api/searches", params={"q": "laptop"}).json()["total"] == 1
    assert client.get("/api/searches", params={"category": "smartphones"}).json()["total"] == 1


def test_export_json_and_csv(client):
    sid = post(client, "gaming laptop under $1000 with 16GB RAM").json()["id"]
    j = client.get(f"/api/searches/{sid}/export", params={"format": "json"})
    assert j.status_code == 200 and j.json()["id"] == sid
    c = client.get(f"/api/searches/{sid}/export", params={"format": "csv"})
    assert c.status_code == 200 and "text/csv" in c.headers["content-type"]
    rows = list(csv.DictReader(io.StringIO(c.text.lstrip("﻿"))))
    assert rows and {"rank", "price_converted", "source_urls", "exclusion_reason"} <= set(rows[0])


@pytest.mark.parametrize("payload", [
    {"query": ""}, {"query": "x" * 501}, {"query": "laptop", "target_currency": "BTC"},
    {"query": "laptop", "simulate_failures": ["database"]}, {"query": "laptop", "unknown_field": 1},
])
def test_invalid_input_is_rejected(client, payload):
    assert client.post("/api/searches", json=payload).status_code == 422


def test_unknown_search_is_404(client):
    assert client.get("/api/searches/doesnotexist").status_code == 404


def test_api_key_is_enforced_when_configured(client, monkeypatch):
    monkeypatch.setenv("APP_API_KEY", "test-key-123")
    get_settings.cache_clear()
    assert client.get("/api/searches").status_code == 401
    assert client.get("/api/searches", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/api/searches", headers={"X-API-Key": "test-key-123"}).status_code == 200
    assert client.get("/api/health").status_code == 200  # public


def test_rate_limit(client, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "2")
    get_settings.cache_clear()
    assert post(client, "tablet under $500").status_code == 201
    assert post(client, "tablet under $500").status_code == 201
    assert post(client, "tablet under $500").status_code == 429


def test_catalog_source_url_resolves(client):
    created = post(client, "gaming laptop under $1000 with 16GB RAM").json()
    catalog_url = next(s["url"] for p in created["products"] for s in p["sources"] if s["source"] == "catalog")
    path = catalog_url.split("localhost:8000", 1)[1]
    assert client.get(path).json()["sku"]


def test_metrics(client):
    post(client, "tablet under $500")
    m = client.get("/api/metrics").json()
    assert m["searches_total"] == 1 and {x["purpose"] for x in m["llm_by_purpose"]} == {"intent", "plan", "recommendation"}
