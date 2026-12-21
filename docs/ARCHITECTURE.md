# Architecture

## Components

```
                       ┌──────────────── Next.js dashboard (:3001) ─────────────────┐
 Reviewer (browser) ──►│ Inbox · Conversation · Approvals · Leads · Workflows ·      │
                       │ Metrics · Knowledge     /api/backend/* proxy (adds API key) │
                       └──────────────────────────────┬──────────────────────────────┘
                                                      │ X-API-Key (server side only)
 Web form / email gateway / WhatsApp ── HMAC ──►┌─────▼──────────── FastAPI (:8001) ───────────────────┐
 Telegram Bot API ◄── long polling / send ─────►│ webhooks · test inbox · dashboard API · OpenAPI docs  │
                                                │ ingest (validate, idempotency) → WorkflowEngine       │
                                                │   classify (LLM + safety net) → retrieve (BM25) →     │
                                                │   CRM (priority, SLA, assignment, lead, reminder) →   │
                                                │   draft (LLM + grounding) → policy → approval → send  │
                                                │ scheduler (reminders) · Telegram poller · audit       │
                                                └─────┬───────────────────────────────┬────────────────┘
                                                      │ SQLAlchemy                    │ httpx
                                                SQLite (15 tables)          LLM provider (Groq / Gemini /
                                                                            Ollama / Anthropic)
```

![workflow](workflow.svg)

## Workflow state machine

One `workflow_runs` row per inbound message. Every transition is committed **in the same transaction** as the step's
writes and a `workflow_events` row, so a crash can never leave a half-applied step.

| State | Set by | Next |
|---|---|---|
| `received` | ingest (with the message, conversation, webhook event) | classify |
| `classified` | classify step (stores `classifications`) | retrieve |
| `knowledge_retrieved` | retrieve step (stores hits + coverage on the run) | crm |
| `crm_updated` | CRM step (priority, SLA, assignee, lead, reminder) | draft |
| `awaiting_approval` | draft step, route `auto_draft` | human approve/edit/reject |
| `escalated` | draft step (policy reasons) or a rejection | human writes/approves a reply |
| `approved` | human approval (audit: reviewer, edited?) | send |
| `sent` | send step (outbound row, outbound message) | (done) |
| `failed` | any step after `STEP_MAX_ATTEMPTS` (records `failed_step`, `error`) | **Retry** resumes that step |

- **Bounded retries:** every automatic step runs with a timeout (`STEP_TIMEOUT_S`) and up to `STEP_MAX_ATTEMPTS`
  attempts with backoff. Each retry is a `retry` event; the last failure is an `error` event plus a `workflow_failed`
  audit entry.
- **Resume:** on startup, runs left in an intermediate state or `approved` are resumed from the step that matches
  their state, so finished steps are not repeated (`test_interrupted_workflow_resumes_from_its_last_state`).
- **Concurrency:** one asyncio lock per run, so a retry click and a background resume cannot execute a step twice;
  a semaphore (`MAX_CONCURRENT_WORKFLOWS`, default 2) bounds parallel workflows so a burst of messages queues in
  `received` instead of overrunning free-tier LLM rate limits.
- **Idempotent send:** `outbound_messages.draft_id` is UNIQUE. A second send attempt reuses the row, and a row
  marked `sent` is never delivered again. One limitation remains: if the process dies after the provider accepted the
  message but before the commit, the resumed send repeats the delivery. The Telegram Bot API has no idempotency key,
  so this boundary is at-least-once. A production setup would reconcile with the provider before resending.

## Routing policy (deterministic)

The model classifies and drafts; `workflow/policy.py` decides. The same table is served by `/api/meta` and shown on
the Metrics page.

| Reason | When | Effect |
|---|---|---|
| `possible_prompt_injection` | instruction-override text detected (EN/AR patterns, tag smuggling) | escalate, holding reply only |
| `sensitive:<reason>` | legal threat, payment data, account security, safety hazard, abuse, press/regulator, data deletion, large refund (model **or** regex) | escalate to support lead, holding reply |
| `low_confidence` | classification confidence < `MIN_CLASSIFICATION_CONFIDENCE` (0.6) | escalate, holding reply |
| `complaint` | category = complaint (a team lead answers complaints, KB FAQ-COMP-01) | escalate to support lead; AI may suggest a reply |
| `needs_triage` | category = other | escalate, holding reply |
| `no_knowledge` | best knowledge coverage < `MIN_KNOWLEDGE_SCORE` (0.35) | escalate, holding reply |
| `partnership` | intent = partnership (business decision) | escalate to sales |
| `model_requested_human` | the drafting model set `needs_human` | escalate |
| `draft_failed_grounding` | draft cites unknown articles, states numbers not in the cited articles/message, promises refunds, asks for secrets, wrong language | escalate, template reply offered instead |
| none | — | auto-draft, waits in the approval queue |

**Priority:** high if urgency is high, a legal/safety/account-security flag, or an angry non-trivial complaint;
medium for medium urgency, complaints or sensitive messages; otherwise low. **SLA** = first-response deadline per
priority. **Assignment:** complaint/sensitive → support lead; refund/payment → billing; sales lead/product inquiry →
sales; support → support; the least-loaded active member of that role gets it.

## Knowledge retrieval

`knowledge.py` indexes 23 synthetic articles (FAQs, policies, products) in **both languages** plus tags (BM25,
k1 = 1.4, b = 0.75). Arabic is normalized (alef/yaa/taa marbuta, diacritics, tatweel, Arabic-Indic digits) and
lightly stemmed (clitic prefixes, common suffixes); English is stemmed (s/es/ed/ing). The search query is the customer's
text **plus** the model's English search queries and product names. This cross-language query is why an Arabic
message finds the right article even when its wording differs.

**Coverage** (the share of the IDF weight of the customer's *own* known terms that an article matches) drives the
`no_knowledge` rule. Auxiliary queries help ranking but do not count toward coverage, so a generic query such as
"availability" cannot make an unknown product ("Bluetooth headphones") look answerable.

## Safety net on top of the model

After the LLM classifies, deterministic checks **add** (never remove) information:
- regex sensitive flags (legal, safety, payment data, account security, abuse, media, data deletion);
- urgency forced to *high* on safety words (smoke, fire, sparks / دخان، حريق…);
- order ID, quantity and product names extracted by regex when the model left them empty;
- prompt-injection patterns, which escalate regardless of the model's opinion.

If the LLM is not configured, times out, rate-limits or returns invalid JSON twice, `rules.classify_rules` (keyword
classifier, EN + Arabic dialect) is used and the run records `generated_by = rules` with the error.

## Data model (15 tables)

`team_members`, `customers` (synthetic, contacts masked in API responses), `conversations` (status, priority, category,
assignee, SLA due/first response), `messages` (inbound/outbound, sandbox flag), `webhook_events` (UNIQUE idempotency
key, payload **SHA-256** instead of the payload, signature checked, duplicate count), `workflow_runs`,
`workflow_events`, `classifications`, `kb_articles`, `drafts` (versions; pending/approved/rejected/superseded; citations;
grounding issues; who created/reviewed), `leads`, `reminders`, `outbound_messages`, `audit_log`, `llm_calls`.

**Data minimisation:** the raw webhook payload is not stored (only its hash and the extracted text); contacts are
masked in the API and logs (`ma***@example.test`); log lines redact API keys, bot tokens, card numbers and emails;
httpx request logging is off because Telegram URLs contain the token.

## Security

- Dashboard API: `X-API-Key` compared in constant time; the key lives only in the Next.js server proxy, which also
  allow-lists the backend routes it forwards.
- Webhooks: HMAC-SHA256 over `"<timestamp>.<raw body>"`, 5-minute replay window, constant-time compare. Unsigned
  webhooks are refused when `APP_ENV=production`. Telegram webhook mode uses Telegram's secret-token header.
- Per-client rate limit on inbound endpoints; 64 KB body limit; strict Pydantic validation (extra fields rejected,
  text 1–4000 chars, event ID charset, at least one contact).
- Prompt injection: customer text is wrapped in delimiters and labelled as data; detection escalates; the model has
  **no tools**: it can only return JSON, and the deterministic policy decides. Nothing it writes is sent without
  a human.
- Fault injection (demo failures) is disabled when `APP_ENV=production`.

## Design decisions

- **Human approval for every outbound message**, including auto-drafts. The brief requires approval before any
  external message. Auto-draft vs escalate decides how much human work is needed, not whether a human is involved.
- **Holding replies** for escalations: the customer can get a safe acknowledgement quickly while the owner works on
  the real answer.
- **LLM for language, rules for decisions:** classification and drafting benefit from the model; routing, priority,
  assignment and grounding are deterministic and testable.
- **SQLite + in-process background tasks** keep the project runnable on a laptop. The state machine and idempotency
  keys mean it could move to a queue (e.g. Redis/RQ) without changing the workflow logic.
- **Telegram** is the real integration because a personal test bot needs no business verification and long polling
  needs no public URL. Email and WhatsApp use realistic mock payloads because they need provider approvals.
