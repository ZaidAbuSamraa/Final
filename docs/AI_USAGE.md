# AI Usage, Prompts and Cost Notes

## Where the model is used

A normal search makes **3 LLM calls**, each with a JSON-schema-constrained output that Pydantic validates:

| Purpose | Prompt | Output schema | Max tokens | What happens on failure |
|---|---|---|---|---|
| Intent extraction | `intent_extraction@v1` (#4801dad83c59) | `SearchRequest` (language, category, keywords, brands, budget, currency, specs, ambiguities, clarification) | 1024 | one repair round → rule-based parser |
| Planning (and ≤ 2 re-plans) | `agent_plan@v1` (#8746e9b8d387) | list of tool calls + rationale + `done` | 1500 | deterministic plan |
| Recommendation | `recommendation@v1` (#2859d8947e73) | recommended key, alternatives, summary, reasons with evidence keys, caveats | 2048 | grounding check → template |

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
million tokens, Gemini 2.5 Flash: $0.30 / $2.50). Local endpoints (Ollama) are recorded as $0. Free tiers are
billed $0 in practice, but the estimate shows the pay-as-you-go price so it stays conservative. Unknown models show "unknown" rather than a guess.

Measured numbers (tokens per search, cost per search, latency) come from the LLM evaluation run. See
[EVALUATION.md](EVALUATION.md). They are not filled in here until that run has been done with a real key.

**No paid service is required.** The project runs fully on the Gemini free tier, a local Ollama model, or with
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
which were then run, tested (92 automated tests, a 14-query evaluation) and reviewed. Before the live review,
the trainee should walk through each module, in particular `agent/runner.py`, `agent/ranking.py`,
`agent/recommend.py` and `agent/tools/base.py`, and practise small modifications, for example changing a ranking
weight, adding a currency peg, or adding a tool to the registry.
