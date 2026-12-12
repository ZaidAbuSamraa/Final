# Initial Milestone: Architecture, Scope, Data Sources, Task Plan

Project 01: AI Product Research & Intelligent Search Agent · started 2026-12-10

## Scope

**In scope (mandatory, from the brief):** bilingual natural-language requests → validated JSON; an agent that plans and
calls ≥ 2 distinct tools including ≥ 1 real external API; normalization, de-duplication and explicit ranking; a
comparison table and source-backed recommendation that never invents prices or availability; a dashboard with history,
filters, results, an agent trace and JSON/CSV export; structured outputs, tool validation, timeouts, bounded retries and a
step limit; persistence of searches, tool results and recommendations; handling of empty results, unavailable
APIs, conflicting data and ambiguous budgets; tests and a ≥ 10-query evaluation.

**Out of scope for now:** user accounts and multi-tenant access, real purchase or affiliate integrations, scraping of
retail websites (not authorized), and the optional distinction features (price monitoring, semantic retrieval,
scheduled reports). These are candidates for later iterations.

## Architecture

See [ARCHITECTURE.md](ARCHITECTURE.md). Next.js dashboard → server-side proxy → FastAPI → agent (LLM planner +
guarded tool registry) → SQLite, plus DummyJSON, Frankfurter and the LLM provider.

## Data sources

| Source | Why |
|---|---|
| Seeded catalog (42 synthetic products, 8 categories, USD/ILS/JOD/SAR) | deterministic second source with designed edge cases (missing price, stale rows, zero stock, cross-source duplicates) |
| DummyJSON products API | real, public, documented REST API with no key, so its use is authorized. Gives live search over laptops, phones, tablets and accessories |
| Frankfurter (ECB rates) + official USD pegs | real currency normalization for local budgets (ILS, JOD, SAR…) |
| LLM: Claude / Gemini free tier / Ollama | intent extraction, planning, recommendation text. No paid service required |

## Task plan

| # | Task | Status |
|---|---|---|
| 1 | Settings, schemas, DB models, seed data | done |
| 2 | LLM layer: providers, versioned prompts, validated structured output, telemetry | done |
| 3 | Tools + registry (allowlist, validation, timeout, retries) | done |
| 4 | Agent loop: intent, plan, guard, execute, re-plan, normalize, rank, compare, recommend + grounding | done |
| 5 | REST API, persistence, export, auth, rate limiting | done |
| 6 | Test suite (offline, recorded fixtures) | done (92 tests) |
| 7 | Dashboard (search, results, comparison, trace, history, metrics) | done |
| 8 | Evaluation set + runner | done (baseline); LLM run pending a key |
| 9 | Documentation, demo script | done |
| 10 | LLM evaluation run, demo video, live review prep | next |
| 11 | Optional distinction feature (price-change monitoring) | backlog |

## Risks

| Risk | Mitigation |
|---|---|
| No approved paid LLM | provider-agnostic layer (Gemini free tier / Ollama), deterministic fallback |
| External API downtime | bounded retries, catalog-only degradation, recorded fixtures for tests |
| DummyJSON has demo data and few specs | specs shown as "unknown" rather than guessed. The catalog provides structured specs |
| Hallucinated prices | deterministic ranking + grounding check on the recommendation text |
