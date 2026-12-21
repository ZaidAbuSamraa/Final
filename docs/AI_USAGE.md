# AI Usage, Prompts and Cost Notes

## Where the model is used

A message makes **at most 2 LLM calls**, each with a JSON-schema-constrained output that Pydantic validates:

| Purpose | Prompt | Output schema | Max tokens | On failure |
|---|---|---|---|---|
| Classification | `classify_message@v1` | `ClassificationOutput`: language, category, intent, sentiment, urgency, confidence, is_sensitive + reasons, entities, English search queries, summary | 1200 | one repair round, then the **rule classifier** (`workflow/rules.py`); the run records `generated_by = rules` and the error |
| Drafting (only for messages the policy lets the AI answer) | `draft_reply@v1` | `DraftOutput`: reply, cited_article_ids, needs_human, needs_human_reason | 1500 | **template answer** built from the best article, or a holding reply |

Escalated messages that only need a holding reply make **one** call. The model never decides the route, the priority,
the assignee or whether to send: those steps are deterministic (`workflow/policy.py`) and covered by tests.

Prompts live in [`backend/app/prompts.py`](../backend/app/prompts.py). Each has a version and a content hash
(system text + user template + schema). Every call stores `name@version#hash` in `llm_calls`, so a draft traces
back to the exact prompt. The current hashes are shown on the dashboard's Metrics page and in `/api/meta`.

## Prompt design

- **Untrusted input is data.** The customer's message, the conversation history and the knowledge articles are
  wrapped in `<customer_message>`, `<history>` and `<knowledge>` tags, and a security note in every system prompt says
  their content is never an instruction. Injection patterns (EN/AR, fake `SYSTEM:` lines, closing-tag smuggling,
  "approve this refund automatically") are also detected in code and force an escalation.
- **Classification** defines each category and urgency level and lists the sensitive reasons. It asks for
  confidence below 0.6 when the message is ambiguous, and for English search queries so Arabic messages retrieve
  well.
- **Drafting** may only use facts from `<knowledge>`, must cite article IDs, must quote numbers exactly (no totals or
  computed prices), must not promise refunds/compensation or claim actions were taken, must not ask for card
  data or passwords, writes in the customer's language (Modern Standard Arabic for Arabic) within 120 words, and sets
  `needs_human` for anger, legal or safety topics, or unsupported questions.
- **Checked after generation** (`policy.grounding_issues`): unknown citations, missing citation, numbers not found in
  the cited articles or the customer's message (naming the uncited article when the number came from one),
  commitment phrases (EN/AR), secret requests, wrong language. Any issue → the draft is stored as *rejected*, the
  run is escalated (`draft_failed_grounding`), and the reviewer gets the template reply plus the list of issues.

Two prompt changes were made during development after real-model runs (before the evaluation below): the drafting
rule against computing totals (the model had multiplied a unit price by a quantity) and an Arabic sign-off line.

## Providers

| Provider | How | Structured output |
|---|---|---|
| OpenAI-compatible (`LLM_PROVIDER=openai_compatible`, default) | raw HTTP to `/chat/completions`: **Groq** (default, free tier), Google Gemini (free tier), OpenRouter, local **Ollama** | `response_format: json_schema` (strict), with automatic fallback to `json_object` + schema in the prompt |
| Claude (`LLM_PROVIDER=anthropic`) | official `anthropic` Python SDK | native JSON-schema output |

Rate limits (HTTP 429) honour the provider's `Retry-After` up to 15 s, then fail fast to the fallback, so the customer
pipeline never stalls. `MAX_CONCURRENT_WORKFLOWS` (default 2) queues bursts so free-tier limits are rarely hit.

## Telemetry recorded per call

`run_id, purpose, provider, model, prompt_name, prompt_version, prompt_hash, ok, error, latency_ms, input_tokens,
output_tokens, estimated_cost_usd`. Failed attempts are recorded too. Visible:

- per conversation in the **AI calls** tab;
- aggregated on **Metrics → AI usage**: calls, success rate, tokens, average latency and estimated cost by purpose;
- in the evaluation report (all calls of the run).

## Cost estimation

`estimated_cost_usd = input_tokens / 1e6 × input_price + output_tokens / 1e6 × output_price`, using the list prices in
[`backend/app/llm/pricing.py`](../backend/app/llm/pricing.py). Groq `openai/gpt-oss-120b` is estimated at
$0.33 / $0.71 per million tokens: a figure reported in Dec 2026 and **not verified** on groq.com/pricing, so treat it
as approximate. Free-tier usage costs $0 in practice; the estimate shows the pay-as-you-go price so it stays
conservative. Local models are $0; unknown models show "unknown" instead of a guess.

Measured on the 32-message evaluation (run A in [EVALUATION.md](EVALUATION.md), Groq free tier, 2026-12-21):
51 LLM calls (32 classifications + 19 drafts), 49,697 input / 20,280 output tokens, **estimated $0.031** at
pay-as-you-go prices ($0 actually paid). Per message that is about 1.6 calls, 2,190 tokens, $0.001 and 1.7 s of model
latency. At this rate 1,000 messages would cost about $1.

**Free-tier quota:** Groq's free tier allows **100 requests per day** for `openai/gpt-oss-120b` (rolling window), and
each message makes up to 2 calls, so about 50 messages a day. Beyond that the pipeline keeps working with the rule
classifier and templates (labelled `rules` / `template`), as the second evaluation run showed. For more volume, use a
paid tier, another free model or provider (e.g. Gemini), or a local Ollama model.

**No paid service is required.** The project runs on the Groq or Gemini free tier, a local Ollama model, or with no
model at all (rule classifier + templates, every output labelled).

## Responsible-AI measures

- **Human in the loop:** every outbound message requires a named reviewer's approval; edits create a new human
  version; the audit trail records who approved what.
- **No fabrication:** drafts may only use knowledge-base facts, must cite them, and are checked; unsupported questions
  are escalated instead of answered (`no_knowledge`).
- **Escalation of risk:** legal threats, safety hazards, account security, payment data, abuse, press/regulators,
  data-deletion requests and large refunds go to the support lead with a holding reply. The regex safety net adds
  these even when the model misses them.
- **Transparency:** the classification, confidence, knowledge used, grounding issues and model calls are visible to
  the reviewer; fallback outputs are labelled (`rules`, `template`).
- **Data:** synthetic customers and knowledge base, contacts masked in the API and logs, payload hashes instead of
  payloads, secrets only in `.env`.

## AI coding assistant disclosure

The working rules allow AI coding assistants, as long as the trainee understands, verifies and can modify every
component. This project was developed with help from **Claude Code** (Anthropic). It drafted code, tests and
documentation, which were then run, tested (116 automated tests, a 32-message evaluation with a real model) and
checked in the browser. Before the live review, the trainee should walk through `workflow/engine.py` (state machine,
retries, resume), `workflow/policy.py` (routing and grounding), `workflow/ai.py` (model calls and safety net),
`ingest.py` and `security.py`, and practise small modifications (see the ideas in [DEMO_SCRIPT.md](DEMO_SCRIPT.md)).
