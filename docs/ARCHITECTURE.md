# Architecture & Workflow

![workflow](workflow.svg)

## Components

```mermaid
flowchart LR
  subgraph Browser
    UI[Next.js dashboard<br/>search · results · trace · history · metrics]
  end
  subgraph Next.js server
    PX[/api/backend proxy<br/>adds X-API-Key, path allowlist/]
  end
  subgraph FastAPI backend
    API[REST API<br/>auth · rate limit · validation]
    AG[ProductResearchAgent]
    REG[ToolRegistry<br/>allowlist · arg validation · timeout · retries]
    LLM[LLM layer<br/>structured outputs · repair · telemetry]
    DB[(SQLite / SQLAlchemy)]
  end
  EXT[(DummyJSON<br/>live product API)]
  FX[(Frankfurter<br/>ECB rates)]
  M[(Claude / Groq / Gemini / Ollama)]

  UI --> PX --> API --> AG
  AG --> LLM --> M
  AG --> REG
  REG --> DB
  REG --> EXT
  REG --> FX
  API --> DB
```

## Agent loop (`backend/app/agent/runner.py`)

```mermaid
sequenceDiagram
  participant U as User
  participant A as Agent
  participant L as LLM
  participant T as Tools
  U->>A: "بدي سماعات عزل ضوضاء تحت 300 شيكل"
  A->>A: prompt-injection screen (flag only)
  A->>L: intent_extraction@v2 (JSON schema)
  L-->>A: SearchRequest JSON
  A->>A: Pydantic validation + budget cross-check (rule parser on failure)
  alt needs clarification
    A-->>U: clarification question (no tools run)
  end
  A->>L: agent_plan@v2 (tools, budget, step limit)
  L-->>A: plan steps
  A->>A: guard: both sources present, step limit, duplicate calls
  par concurrent
    A->>T: search_catalog
    A->>T: search_external_products
    A->>T: convert_currency
  end
  T-->>A: raw records (or errors after bounded retries)
  opt nothing relevant or a source failed (≤ AGENT_MAX_REPLANS)
    A->>L: agent_plan@v2 mode=replan + observations
    A->>T: broadened search
  end
  A->>A: normalize → de-duplicate (conflicts) → rank (explicit weights)
  A->>T: compare_products(top 5)
  A->>L: recommendation@v2 (top 5 as data)
  A->>A: grounding check (keys, prices, numbers) → template if it fails
  A-->>U: ranked table, comparison, recommendation, trace
```

### Why plan-and-execute instead of a free-running tool loop

The planner (LLM) proposes a list of tool calls up front; the executor runs independent calls
**concurrently**, then lets the planner **re-plan** only when results are empty or a source failed.
This keeps the agent's behaviour visible in the trace, bounds the cost (normally 3 LLM calls per
search: intent, plan, recommendation), and makes every safety rule enforceable in code rather than
in the prompt.

## Guard rails

| Risk | Control | Code |
|---|---|---|
| Model invents fields / malformed JSON | JSON-schema structured output + Pydantic validation + one repair round | `llm/__init__.py: call_structured` |
| Model invents a budget | budget numbers must appear in the query | `intent.cross_check` |
| Unknown / dangerous tool | allowlist; unknown tool → `blocked` | `tools/base.py: ToolRegistry.execute` |
| Bad tool arguments | per-tool Pydantic model (`extra="forbid"`, ranges, enums) | `tools/*.py` |
| Hanging API | `asyncio.wait_for(TOOL_TIMEOUT_S)` | `ToolRegistry.execute` |
| Flaky API | bounded retries with exponential backoff, only for retryable errors (timeouts, 5xx, 429, network) | `ToolRegistry.execute` |
| Runaway agent | `AGENT_MAX_STEPS` tool calls, `AGENT_MAX_REPLANS`, duplicate-call blocking | `runner.execute` |
| Planner skips a source | policy guard appends the missing search | `runner._run` |
| LLM outage | rule parser + deterministic plan + template recommendation (labelled) | `rules.py`, `deterministic_plan`, `template_recommendation` |
| Invented prices / products in the recommendation | grounding check: product keys must exist, every number must appear in the data, no unpriced pick when a budget exists | `recommend.grounding_issues` |
| Prompt injection (query or external data) | `<user_query>` / `<tool_data>` delimiters + "data, not instructions" system rule, regex screen (flagged in trace), sanitized/truncated external text, read-only tools, grounding check on output | `prompts.py`, `rules.detect_injection`, `external.sanitize_text` |
| Secrets | `.env` only (git-ignored); proxy keeps the API key server-side; log redaction | `config.py`, `route.ts`, `security.redact` |
| Abuse | X-API-Key auth (constant-time compare), per-IP rate limit on searches, input length limits | `security.py`, `schemas.SearchCreate` |

## Normalization, de-duplication and conflicts (`agent/normalize.py`)

Every record becomes a `ProductRecord` with: name, brand, category, original price + currency,
price converted to the request currency (with FX rate and rate source), availability (from stock
or the API's status), rating, canonical specs, source URL, retrieval time, data-updated time,
`is_stale`, `missing_fields`, `conflicts`, `sources`.

- **Missing data** stays `None` and is listed in `missing_fields`. It is never estimated.
- **Stale data**: catalog rows older than `STALE_AFTER_DAYS` (30). External API prices are treated as current at retrieval time.
- **Duplicates**: same brand + same model identifiers + token Jaccard ≥ 0.75 (`iPhone 13` ≠ `iPhone 13 Pro`). The more complete record is kept and the others' sources are attached.
- **Conflicts** (price differs > 2 %, or availability differs): both values are kept. The **fresher** source wins, and the UI shows the resolution.

## Ranking (`agent/ranking.py`)

1. **Hard constraints exclude** (and the reason is shown): different category, brand not requested,
   out of stock when stock is required, converted price over `budget_max`, a known spec that fails.
2. **Soft criteria score** the rest (weights in `.env`, sum = 1, displayed in the UI):

| Criterion | Weight | Scoring |
|---|---|---|
| budget_fit | 0.25 | 1 inside the range; below `budget_min` falls linearly to 0 at half of it; unknown price → 0 |
| spec_match | 0.20 | verified spec = 1, unknown = 0.25 |
| relevance | 0.20 | share of the specific brand/model words found in the name (model numbers weigh half) |
| availability | 0.15 | in stock 1 · low 0.7 · unknown 0.3 · out 0 |
| rating | 0.08 | rating / 5 (unknown 0.5) |
| value | 0.08 | cheapest 1 → most expensive 0 |
| freshness | 0.04 | fresh 1 · stale 0.3 |

Every product carries its `score_breakdown` and `spec_checks`. In the dashboard, the "why?" button shows them.

## Data model

```mermaid
erDiagram
  searches ||--o{ agent_steps : has
  searches ||--o{ tool_results : has
  searches ||--o{ result_products : has
  searches ||--o| recommendations : has
  searches ||--o{ llm_calls : has
  searches {
    string id PK
    datetime created_at
    text raw_query
    string language
    string category
    string status
    json request_json
    json comparison_json
    json warnings
    json sources_status
  }
  agent_steps { int step_no  string kind  string name  string status  json input_json  json output_json  int attempts  int duration_ms }
  tool_results { int step_no  string tool  bool ok  int item_count  json payload }
  result_products { int position  string product_key  bool included  float score  json product_json }
  recommendations { string generated_by  json recommendation_json }
  llm_calls { string purpose  string provider  string model  string prompt_version  string prompt_hash  int latency_ms  int input_tokens  int output_tokens  float estimated_cost_usd }
  catalog_products { string sku PK  string name  string name_ar  string brand  string category  float price  string currency  int stock  json specs  datetime last_updated }
```

## Data sources

| Source | Type | Auth | Notes |
|---|---|---|---|
| Seeded catalog (`backend/data/seed_catalog.json`) | internal, SQLite | — | 42 synthetic products across 8 categories in USD/ILS/JOD/SAR. Includes deliberate edge cases: missing price (LAP-006), stale rows, zero stock, and products that also exist in DummyJSON with different prices (MacBook Pro 14, Lenovo Yoga 920, iPhone 13 Pro, Galaxy S10). |
| DummyJSON products API (`https://dummyjson.com/docs/products`) | public REST API | none | Free and documented, so its use here is authorized. Endpoints: `/products/search`, `/products/category/{slug}`. Prices are USD demo data. |
| Frankfurter (`https://api.frankfurter.dev/v1`) | public REST API | none | ECB reference rates for EUR, GBP, ILS and TRY. JOD, SAR, AED and QAR use their official fixed USD pegs. |

## Key decisions & trade-offs

- **Provider-agnostic LLM layer.** Claude goes through the official SDK. A generic OpenAI-compatible client lets the project run on a free tier or a local model, as the brief asks: no paid services without approval.
- **Deterministic fallback everywhere.** The demo still works when the model is down. Fallback output is clearly labelled, so it can't pass as AI output.
- **The ranking is deterministic, not LLM-decided.** Ranking must be explicit and reproducible. The LLM explains the ranking but does not produce it.
- **SQLite by default.** Zero setup for reviewers. SQLAlchemy keeps PostgreSQL a one-line change (`DATABASE_URL`).
- **Synchronous request/response.** A search takes about 1–6 s, so a job queue would add complexity without benefit at this scale.
