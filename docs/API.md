# API Reference

Base URL: `http://localhost:8000`. The interactive OpenAPI documentation (Swagger UI) is at **`/docs`**, and the
raw schema is at `/openapi.json`.

**Authentication.** When `APP_API_KEY` is set (always in shared environments), every `/api/*` route
except `/api/health` and `/api/catalog/{sku}` requires the header `X-API-Key: <key>`. The comparison is
constant-time, and a wrong or missing key returns `401`. The dashboard calls the API through its own
server-side proxy (`/api/backend/*`), so the key never reaches the browser.

**Rate limit.** `POST /api/searches` allows `RATE_LIMIT_PER_MINUTE` requests per client IP (default 30) and returns `429` beyond that.

**Errors.** `422` for invalid input (Pydantic error list in `detail`), `401`, `404`, `429`. Unexpected
errors return `500` with `{detail, request_id}` and never include a stack trace. Every response carries an `X-Request-ID` header.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/searches` | Run the agent on a natural-language request; stores and returns the full result |
| `GET` | `/api/searches` | Search history with filters (`q`, `status`, `language`, `category`, `limit`, `offset`) |
| `GET` | `/api/searches/{id}` | Full stored result (request, ranked + excluded products, recommendation, comparison, trace, LLM calls) |
| `GET` | `/api/searches/{id}/export?format=json\|csv` | Download the result as JSON or CSV (CSV has a UTF-8 BOM so Excel shows Arabic correctly) |
| `DELETE` | `/api/searches/{id}` | Delete a stored search and all its rows |
| `GET` | `/api/meta` | Tools, ranking weights and criteria, agent limits, prompt versions, currencies, categories |
| `GET` | `/api/metrics` | LLM calls/tokens/cost/latency by purpose, searches by status |
| `GET` | `/api/health` | Liveness + LLM configuration (no secrets). Public |
| `GET` | `/api/catalog/{sku}` | Source page of a seeded-catalog product (the `source_url` of catalog results). Public, read-only |

### `POST /api/searches`

Request body (`SearchCreate`, unknown fields rejected):

| Field | Type | Rules |
|---|---|---|
| `query` | string | 2–500 chars, control characters stripped |
| `target_currency` | string \| null | one of `USD EUR GBP ILS TRY JOD SAR AED QAR`; default = the budget currency, else `DEFAULT_CURRENCY` |
| `include_external` | bool | default `true`; `false` searches the catalog only |
| `simulate_failures` | list | any of `external_api`, `fx_api`, `catalog`, `llm`, for demos. Ignored when `APP_ENV=production` or `ALLOW_FAULT_INJECTION=false` |

```bash
curl -X POST http://localhost:8000/api/searches \
  -H "X-API-Key: $APP_API_KEY" -H "Content-Type: application/json" \
  -d '{"query": "tablet between 300 and 500 USD, in stock"}'
```

Response `201` (`SearchResult`, abbreviated). This is real output from a run **without** an LLM key, so it shows the labelled fallback:

```json
{
  "id": "14cc47eb4c5a4759bd39de0bb75c7038",
  "status": "completed_with_warnings",
  "query": "tablet between 300 and 500 USD, in stock",
  "request": {
    "language": "en", "category": "tablets", "keywords": ["tablet"], "brands": [],
    "budget_min": 300.0, "budget_max": 500.0, "currency": "USD", "budget_is_approximate": false,
    "specs": [], "must_be_in_stock": true, "ambiguities": [],
    "assumptions": ["parsed by the rule-based fallback parser (LLM unavailable)"],
    "needs_clarification": false, "clarification_question": null
  },
  "target_currency": "USD",
  "products": [
    {
      "product_key": "catalog:TAB-001", "name": "Apple iPad 10th Gen", "brand": "Apple", "category": "tablets",
      "price": 349.0, "currency": "USD", "price_converted": 349.0, "target_currency": "USD",
      "fx_rate": 1.0, "fx_source": "identity", "availability": "in_stock", "stock": 18, "rating": 4.6,
      "specs": {"storage_gb": 64, "screen_inches": 10.9},
      "source_url": "http://localhost:8000/api/catalog/TAB-001",
      "retrieved_at": "2026-12-12T17:21:26Z", "data_updated_at": "2026-12-10T16:50:26Z",
      "is_stale": false, "missing_fields": [], "conflicts": [],
      "sources": [{"source": "catalog", "source_id": "TAB-001", "url": "http://localhost:8000/api/catalog/TAB-001",
                   "retrieved_at": "2026-12-12T17:21:26Z", "price": 349.0, "currency": "USD"}],
      "score": 0.9602,
      "score_breakdown": {"budget_fit": 1.0, "spec_match": 1.0, "relevance": 1.0, "availability": 1.0,
                          "rating": 0.92, "value": 0.582, "freshness": 1.0},
      "spec_checks": [], "rank": 1, "included": true, "exclusion_reason": null
    }
  ],
  "excluded_products": [{"product_key": "catalog:TAB-004", "exclusion_reason": "out of stock", "...": "..."}],
  "recommendation": {
    "recommended_product_key": "catalog:TAB-001",
    "alternative_product_keys": ["dummyjson:161", "catalog:TAB-002"],
    "summary": "Recommended: Apple iPad 10th Gen at 349.00 USD (in stock) ...",
    "reasons": [{"text": "Within budget (349.00 USD).", "evidence_product_keys": ["catalog:TAB-001"]}],
    "caveats": [], "generated_by": "template", "grounding_passed": true, "grounding_issues": []
  },
  "comparison": {"spec_keys": ["storage_gb", "screen_inches", "ram_gb", "battery_mah"], "rows": ["..."],
                 "highlights": {"cheapest": "catalog:TAB-003", "highest_rated": "catalog:TAB-001",
                                "best_storage_gb": "catalog:TAB-002", "best_ram_gb": "catalog:TAB-002"}},
  "warnings": ["LLM unavailable for intent extraction; used the rule-based parser (LLM provider not configured)"],
  "trace": [
    {"step_no": 3, "kind": "tool", "name": "search_catalog", "status": "ok", "attempts": 1, "duration_ms": 4,
     "input": {"query": "tablet", "category": "tablets", "max_price": 500.0, "currency": "USD", "limit": 15},
     "output": {"count": 4, "items": ["..."], "new_products": 4}}
  ],
  "sources_status": {"llm": "not_configured", "catalog": "ok", "external_api": "ok", "fx_api": "ok"},
  "llm": {"provider": null, "model": null, "configured": false, "calls": []},
  "usage": {"calls": 3, "input_tokens": 0, "output_tokens": 0, "estimated_cost_usd": 0.0, "latency_ms": 0},
  "duration_ms": 821
}
```

With an LLM configured, `llm.calls` has one entry per model call:
`{purpose, model, prompt: "name@version#hash", ok, error, latency_ms, input_tokens, output_tokens, estimated_cost_usd}`,
`usage` holds their totals, and `recommendation.generated_by` is `"llm"` when the text passed the grounding check.

`status` values:

| Status | Meaning |
|---|---|
| `completed` | results ranked, recommendation produced, no warnings |
| `completed_with_warnings` | results produced, but something needs attention: an ambiguity, a failed source, the LLM fallback, a currency assumption, or an injection flag |
| `no_match` | no product passed the hard constraints; `recommended_product_key` is `null` and `excluded_products` explains why |
| `needs_clarification` | the request names no searchable product; `request.clarification_question` is set and no tools ran |
| `failed` | unexpected internal error (logged with a request id) |

Trace step `kind`: `security`, `intent`, `plan`, `replan`, `tool`, `guard`, `normalize`, `rank`, `recommend`.
Step `status`: `ok`, `warning`, `error`, `blocked` (invalid or disallowed tool call), `skipped` (duplicate call / clarification).

### `GET /api/searches`

```bash
curl -H "X-API-Key: $APP_API_KEY" "http://localhost:8000/api/searches?language=ar&status=completed&limit=20"
```

```json
{"total": 1, "items": [{"id": "…", "created_at": "…", "query": "بدي جوال سامسونج بحدود ٥٠٠ دولار",
  "status": "completed", "language": "ar", "category": "smartphones", "result_count": 3,
  "top_product": "Samsung Galaxy A55 5G", "duration_ms": 961, "warnings": 0}]}
```

### `GET /api/searches/{id}/export?format=csv`

Columns: `included, rank, score, product_key, name, brand, category, price, currency, price_converted,
target_currency, fx_source, availability, stock, rating, is_stale, data_updated_at, retrieved_at,
missing_fields, conflicts, exclusion_reason, source_urls, specs`. Ranked products come first, then excluded ones with their reasons.
