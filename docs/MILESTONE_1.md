# Initial Milestone: Architecture, Scope, Data Sources, Task Plan

Project 02: AI Customer Support & Sales Automation · started 2026-12-14

## Scope

**In scope (mandatory, from the brief):** inbound webhook and test inbox; one real messaging integration where
authorized plus mock payloads for channels needing approvals; classification of language, intent, sentiment and
urgency into structured JSON; identification of sales leads, product inquiries, complaints and support requests;
retrieval of FAQs, policies and product records; grounded Arabic/English reply drafts; escalation of uncertain,
sensitive or unsupported questions; the workflow receive → classify → retrieve → draft → approve or escalate → log;
lead status, assignments and follow-up reminders; a dashboard (inbox, conversation history, lead pipeline, approval
queue, workflow status, metrics); persistent workflow states, idempotency, validation, retries and an audit trail;
synthetic data and human approval before any external message; ≥ 20 labelled messages with an accuracy report and the
required routing demonstrations.

**Optional (chosen):** knowledge base with citations (cited article IDs, grounding checks, links in the UI) and SLA
timers. **Not chosen:** a visual workflow builder (the policy is a documented table and environment thresholds instead).

**Out of scope:** real email/WhatsApp providers (they need business verification), production CRM integrations,
multi-tenant user accounts and roles beyond an API key plus a reviewer name.

## Architecture

See [ARCHITECTURE.md](ARCHITECTURE.md). Next.js dashboard → server-side proxy (API key) → FastAPI → persistent
workflow engine (LLM classification/drafting + deterministic policy) → SQLite; Telegram Bot API and an LLM provider as
external services.

## Data sources

| Source | Why |
|---|---|
| Knowledge base: 23 bilingual synthetic articles (FAQs, policies, products) for the fictional store "Sahel Tech" | retrieval and grounding; edge cases: out-of-stock product, low stock, warranty differences, refund limits |
| 32 labelled synthetic customer messages (AR, EN, mixed; sales, inquiries, complaints, support, other, sensitive, injection) | test inbox and evaluation |
| Synthetic team (6) and customers (4, `example.test`) | assignment and CRM |
| Telegram Bot API (own test bot) | real, authorized messaging integration with no business verification needed |
| LLM: Groq free tier (`openai/gpt-oss-120b`), with Gemini, Ollama or Claude possible | classification and drafting; no paid service required |

## Task plan

| # | Task | Status |
|---|---|---|
| 1 | Data model, settings, synthetic KB and team | done |
| 2 | Channel parsers, HMAC webhooks, idempotent ingest | done |
| 3 | LLM layer (reused from Project 01): structured outputs, retries, telemetry | done |
| 4 | Classification prompt + rule fallback + safety net | done |
| 5 | Bilingual retrieval with coverage | done |
| 6 | Workflow engine: steps, retries, resume, failure injection | done |
| 7 | Routing policy, priorities, SLA, assignment, leads, reminders | done |
| 8 | Drafting prompt, grounding checks, templates, approval/reject/edit, sandbox + Telegram send | done |
| 9 | Dashboard: inbox, conversation, approvals, leads, workflows, metrics, knowledge | done |
| 10 | Tests (116), labelled dataset (32), evaluation (rules vs LLM) | done |
| 11 | Documentation, demo script | done |
| 12 | Demo video, live review | to do (trainee) |

## Risks

- **Free-tier rate limits** (Groq 8k tokens/min): many simultaneous messages fall back to rules. Mitigated by
  Retry-After handling, the rule fallback, and pacing in the evaluation.
- **Small labelled set:** 32 messages, so the accuracy numbers have wide error bars; labels are documented with
  alternatives for genuinely ambiguous messages.
- **Rule baseline tuned on the same set:** reported as an optimistic upper bound for the fallback path.
