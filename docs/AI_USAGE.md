# AI Usage, Prompts and Cost Notes

## Where the model is used

A normal search makes **3 LLM calls**, each with a JSON-schema-constrained output that Pydantic validates:

| Purpose | Prompt | Output schema | Max tokens | What happens on failure |
|---|---|---|---|---|
| Intent extraction | `intent_extraction@v2` (#6ecf5c1fcbc9) | `SearchRequest` (language, category, keywords, brands, budget, currency, specs, ambiguities, clarification) | 1024 | one repair round → rule-based parser; budgets not in the query are dropped, brands/specs the rule parser finds verbatim are filled in |
| Planning (and ≤ 2 re-plans) | `agent_plan@v2` (#429a07d93187) | list of search/FX tool calls + rationale + `done` (comparison runs after ranking, never planned) | 1500 | deterministic plan |
| Recommendation | `recommendation@v2` (#93334dbbe6a1) | recommended key, alternatives, summary, reasons with evidence keys, caveats | 2048 | grounding check → template |

The model never ranks products, computes prices or converts currencies. Those steps are deterministic, so
they are explicit and reproducible. The model interprets the request, plans the tool calls, and explains the
ranking in the user's language.

Prompts live in [`backend/app/prompts.py`](../backend/app/prompts.py). Each has a version and a content
hash (system text + user template + schema). Every call stores `name@version#hash` in the `llm_calls`
table, so any result traces back to the exact prompt. Bump the version when the wording or the schema changes.

## Providers

| Provider | How | Structured output |
|---|---|---|
| Claude (`LLM_PROVIDER=anthropic`) | official `anthropic` Python SDK, `messages.create(output_config={"format": {"type": "json_schema", …}, "effort": "low"})`; the server-side refusal fallback is enabled for `claude-opus-5` | native JSON-schema output |
| OpenAI-compatible (`LLM_PROVIDER=openai_compatible`) | raw HTTP to `/chat/completions`: Google Gemini (free tier), Groq, OpenRouter, local Ollama | `response_format: json_schema`, with automatic fallback to `json_object` + schema in the prompt if the endpoint rejects it |

Default effort is `low`: extraction, planning and short grounded summaries are simple tasks, and lower
effort keeps latency and cost down. Raise `LLM_EFFORT` if quality needs it.

## Telemetry recorded per call

`purpose, provider, model, prompt_name, prompt_version, prompt_hash, ok, error, latency_ms,
input_tokens, output_tokens, estimated_cost_usd`. Failed attempts are recorded too, so retries are visible. The data appears:

- per search in the **"LLM calls"** tab and the `usage` block of the API response;
- aggregated in **`/metrics`** (dashboard "AI usage"): calls, success rate, tokens, average latency and estimated cost by purpose;
- in the evaluation report (tokens and cost for the whole query set).

## Cost estimation

`estimated_cost_usd = input_tokens / 1e6 × input_price + output_tokens / 1e6 × output_price`, using the public
list prices in [`backend/app/llm/pricing.py`](../backend/app/llm/pricing.py) (e.g. Claude Opus 5: $5 / $25 per
million tokens, Gemini 2.5 Flash: $0.30 / $2.50, Groq `openai/gpt-oss-120b`: $0.33 / $0.71 as reported in Dec 2026, unverified). Local endpoints (Ollama) are recorded as $0. Free tiers are
billed $0 in practice, but the estimate shows the pay-as-you-go price so it stays conservative. Unknown models show "unknown" rather than a guess.

Measured on the 14-query evaluation with Groq `openai/gpt-oss-120b` (free tier), 2026-12-13: 39 LLM calls,
73,972 tokens, estimated $0.0339 at pay-as-you-go prices ($0 actually paid). That is per search about 2.8 calls, 5,300 tokens,
$0.0024 and 6.3 s end-to-end (LLM latency included). Details: [EVALUATION.md](EVALUATION.md).

**No paid service is required.** The project runs fully on the Groq or Gemini free tier, a local Ollama model, or with
no model at all (the labelled deterministic fallback).

## Responsible-AI measures

- **No fabrication.** Prices, availability and specs shown in the UI always come from source records. The LLM
  text is rejected if it cites an unknown product, recommends an unpriced product when a budget exists, or
  mentions a number that does not appear in the data.
- **Transparency.** Missing, stale and conflicting data is flagged on each product and in the recommendation's caveats.
  Fallback output is labelled "Template (deterministic)". The full agent trace is visible.
- **Prompt-injection resistance.** Delimited untrusted data, a "data, not instructions" rule in every system prompt,
  input screening, sanitized external text, read-only allowlisted tools, and output grounding.
- **Data.** Synthetic catalog, public demo API, no personal data, secrets only in `.env`.

## AI coding assistant disclosure

The working rules allow AI coding assistants, as long as the trainee understands and can modify every component.
This project was developed with help from **Claude Code** (Anthropic). It drafted code, tests and documentation,
which were then run, tested (97 automated tests, a 14-query evaluation) and reviewed. Before the live review,
the trainee should walk through each module, in particular `agent/runner.py`, `agent/ranking.py`,
`agent/recommend.py` and `agent/tools/base.py`, and practise small modifications, for example changing a ranking
weight, adding a currency peg, or adding a tool to the registry.
