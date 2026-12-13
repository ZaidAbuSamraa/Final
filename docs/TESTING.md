# Testing

```bash
cd backend
pytest -q        # → 98 passed (≈30 s), fully offline
```

The tests need **no network and no API key**:

- External HTTP (DummyJSON, Frankfurter) is mocked with **respx** using responses **recorded from the real
  DummyJSON API** (`tests/fixtures/dummyjson_products.json`, 38 products).
- The LLM is a **scripted provider** (`app/llm/mock.py`). It returns realistic structured outputs, or errors on purpose, so every agent branch is reproducible.
- Every test runs against a fresh, seeded SQLite database in a temp folder.

Latest run: **98 passed, 0 failed** (Windows 11, Python 3.14, 2026-12-13).

## Inventory (76 test functions, 98 cases with parametrization)

| File | Cases | What it proves |
|---|---|---|
| `test_rules.py` | 30 | Arabic/English budget parsing (under / around / between / Arabic-Indic digits / `1.5k`), model numbers and spec numbers are **not** budgets, currency detection (₪, شيكل, دينار, €…), spec extraction, brand inference from product lines, brand + model without a category is still searchable, ambiguity flags, clarification in the user's language, prompt-injection detection (EN/AR, tag smuggling) |
| `test_llm_and_intent.py` | 10 | valid LLM JSON → `SearchRequest`; **an invented budget is discarded**; a brand/spec the model missed (ايفون → Apple, noise cancelling) is filled in from the query; a schema violation triggers exactly one repair round; LLM outage → rule-parser fallback with bounded retries; non-retryable errors are not retried; JSON-fence tolerance; request validation (length, currency, negative budget, swapped range); prompt versioning/hash; **a provider rate limit waits for a short `Retry-After` but fails fast (→ fallback) on a long one** |
| `test_tools.py` | 12 | **unknown tool blocked**, invalid arguments blocked before execution, **timeouts retried a bounded number of times**, non-retryable errors stop immediately, **5xx retried then reported**, API shape change detected, simulated failures, catalog category/budget filtering keeps unknown-price items, external results carry source URL + retrieval time, live FX vs official pegs, concurrent conversions share one rate request, external text sanitization |
| `test_normalize_rank.py` | 9 | **missing price flagged, never invented**; stale detection; currency conversion with rate + source; FX failure leaves the price unconverted; **duplicates merged across sources with a price conflict that prefers the fresher source**; an availability conflict takes stock from the same (fresher) source; different models (`iPhone 13` vs `13 Pro`) not merged; hard constraints exclude with reasons; weights sum to 1; every product has a score breakdown; spec checks (≥, contains, =, unknown) |
| `test_recommend.py` | 9 | grounded LLM recommendation accepted; **invented price rejected → template with the real price**; unknown product rejected; an unpriced product can't be recommended when a budget exists; **an out-of-stock product can't be recommended over an available one**; extra alternatives from the model are trimmed instead of failing the search; data caveats always added; no-match never recommends; Arabic template |
| `test_agent.py` | 14 | end-to-end runs (below), incl. a planned `compare_products` (seen with a real model) being dropped by the guard |
| `test_api.py` | 14 | persistence + retrieval, history filters, JSON/CSV export, **invalid input → 422**, 404, **API-key enforcement**, **rate limit → 429**, catalog source URL resolves, metrics |

## Assignment acceptance tests → automated tests

| Brief requirement | Test(s) |
|---|---|
| Compare ≥ 3 matching products; show each source and the ranking rationale | `test_agent.py::test_compares_three_products_with_sources_and_rationale` |
| Ambiguous request | `test_ambiguous_budget_is_handled_explicitly`, `test_unclear_request_asks_for_clarification_without_searching` |
| No-match search without fabricated results | `test_no_match_returns_no_fabricated_results`, `test_recommend.py::test_no_match_never_recommends_a_product` |
| Failed external API without fabricated results | `test_failed_external_api_degrades_gracefully` (DummyJSON returns 500 → 3 attempts → catalog-only results, warning, `external_api: error`) |
| Unavailable APIs (FX) | `test_simulated_failures_for_demo`, `test_fx_failure_marks_conversion_missing` |
| Conflicting information | `test_duplicates_merge_and_price_conflict_prefers_fresher_source` |
| Max agent-step limit | `test_step_limit_is_enforced` (planner asks for 30 calls, limit 4) |
| Tool-call validation | `test_unknown_tool_is_blocked`, `test_invalid_arguments_are_blocked_before_running`, `test_disallowed_and_duplicate_tool_calls_are_blocked` |
| Timeouts and bounded retries | `test_timeout_is_retried_a_bounded_number_of_times`, `test_external_api_5xx_is_retried_then_reported` |
| Prompt injection | `test_prompt_injection_in_query_is_flagged_and_cannot_inject_a_product` (a compromised LLM output that recommends "Super Deal X for $1" is rejected by the grounding check), `test_rules.py::test_prompt_injection_is_detected` |
| Invalid inputs | `test_api.py::test_invalid_input_is_rejected` (empty, > 500 chars, bad currency, bad failure flag, unknown field) |
| Model failure | `test_llm_outage_falls_back_to_deterministic_pipeline`, `test_llm_and_intent.py::test_llm_outage_falls_back_to_rule_parser` |
| Access control | `test_api_key_is_enforced_when_configured` |
| Arabic support | `test_arabic_request_in_shekels`, `test_arabic_request_parsed_into_validated_request`, `test_arabic_template` |
| ≥ 10 documented queries with retrieval accuracy and recommendation relevance | `backend/eval/` → [EVALUATION.md](EVALUATION.md) |

## Manual checks done in the dashboard

- Search → result page: recommendation card, structured request, data-source status, ranked table with
  filters (source, available only, max price, sort), "why?" score breakdown, comparison matrix with
  highlights, excluded list with reasons, step-by-step trace, LLM-calls tab.
- Export JSON/CSV downloads. The CSV opens in Excel with Arabic text intact (UTF-8 BOM).
- History filters by text, status, language and category. Delete asks for confirmation.
- Demo failure toggles (external API, FX API, LLM) produce warnings and never invent data.
- Unauthenticated calls to the backend return 401. The browser never sees the API key (it goes through the server-side proxy).
