# Project 02: AI Customer Support & Sales Automation

GRIDS Apps · AI & Automation Stack Engineering · Individual practical project

A small business (the fictional smart-home store **Sahel Tech**, all data synthetic) receives customer messages in
**Arabic and English** from a web form, email, WhatsApp and Telegram. For every message the system:

1. **receives** it through a signed, idempotent webhook (or the dashboard's test inbox);
2. **classifies** it with an LLM into validated JSON: language, category (sales lead / product inquiry / complaint /
   support request / other), intent, sentiment, urgency, confidence, sensitive topics and entities. A deterministic
   safety net runs on top of the model;
3. **retrieves** business knowledge (23 bilingual FAQs, policies and product records) with BM25 and a coverage score;
4. **updates the CRM**: sets priority and an SLA timer, assigns the least-loaded team member for the right role, and
   creates or updates a **sales lead** with a **follow-up reminder**;
5. **drafts** a grounded reply in the customer's language that cites its sources. The draft is **checked** for
   invented numbers, unknown citations, refund promises, requests for card data and wrong language;
6. **routes** it with a documented, deterministic policy: *auto-draft* (waits for approval) or *escalate* (sensitive,
   complaint, low confidence, no knowledge, prompt injection…) with a safe holding reply;
7. **waits for a human**: approve, edit, reject or write a reply. **Nothing is sent without approval**;
8. **sends** the approved reply (sandbox by default, real Telegram optional) and **logs** every step, model call and
   human action in an audit trail.

![workflow](docs/workflow.svg)

## Requirement coverage (assignment brief, Project 02)

| Requirement | Where |
|---|---|
| Working inbound webhook + test inbox | `POST /webhooks/{generic,email,whatsapp,telegram}` (HMAC-signed), `POST /api/test-inbox`, dashboard *Test inbox* |
| Real email or messaging integration where authorized | **Telegram Bot API** (`channels/telegram_poll.py`, `channels/outbound.py`): long polling, no public URL needed; your own bot token |
| Mock payloads where approvals are unavailable | Email (`parse_email`) and **WhatsApp Cloud API** payload shape (`parse_whatsapp`), `scripts/send_webhook.py` |
| Classify language, intent, sentiment, urgency → structured JSON | `workflow/ai.py`, `prompts.CLASSIFY_PROMPT` (JSON schema), `schemas.ClassificationOutput` |
| Identify sales leads, product inquiries, complaints, support requests | `category` field + lead creation in `engine._update_lead` |
| Retrieve FAQs, policies, product records | `knowledge.py` (bilingual BM25, coverage score), `data/knowledge_base.json` |
| Grounded Arabic/English drafts | `prompts.DRAFT_PROMPT`, `policy.grounding_issues`, template fallback; citations shown and linked in the UI |
| Escalate uncertain, sensitive or unsupported questions | `policy.decide` (documented in `POLICY_DOC`, shown on */metrics*) |
| receive → classify → retrieve → draft → approve/escalate → log | `workflow/engine.py` persistent state machine; timeline per message |
| Lead status, assignments, follow-up reminders | `leads`, `reminders` tables, least-loaded assignment, `scheduler.py`, */leads* pipeline |
| Dashboard: inbox, history, lead pipeline, approval queue, workflow status, metrics | `frontend/app/` → `/`, `/conversations/[id]`, `/leads`, `/approvals`, `/workflows`, `/metrics`, `/knowledge` |
| Persistent states, idempotency, validation, retries, audit trail | `workflow_runs.state`, UNIQUE `webhook_events.idempotency_key`, Pydantic, bounded step retries + resume, `audit_log` |
| Only necessary data, synthetic records | contacts masked in the API and logs, payload *hash* not payload stored, `is_synthetic`, `example.test` domains |
| Human approval before any external message; no production accounts | `engine.approve` → `send_approved` only; `OUTBOUND_MODE=sandbox` default; Telegram live only with your own bot |
| ≥ 20 labelled messages (AR/EN, sales, support, complaint) + accuracy | `data/sample_messages.json` (**32**), `eval/run_eval.py` → [docs/EVALUATION.md](docs/EVALUATION.md) |
| High-priority complaint, low-confidence inquiry, duplicate webhook, failed downstream step | `tests/test_workflow.py`, `tests/test_api.py`, demo steps in [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) |
| Lead follow-up reminder + complete approval flow with sandbox outbound | `test_follow_up_reminder_becomes_due`, `test_complete_approval_flow_with_edit_sends_in_sandbox`, `test_full_approval_flow_over_http` |
| Optional: KB with citations, SLA timers | citations + grounding checks; SLA per priority with breach tracking (inbox, approvals, metrics) |
| Model/provider, prompt versions, latency, tokens, cost | `llm_calls` table, *AI calls* tab per conversation, */metrics*, [docs/AI_USAGE.md](docs/AI_USAGE.md) |
| Prompt injection, invalid input, failure tests; no secrets committed | [docs/TESTING.md](docs/TESTING.md), `.env.example`, `.gitignore` |

## Stack

- **Backend:** Python 3.12+ · FastAPI · SQLAlchemy 2 · SQLite · httpx · Pydantic v2
- **AI:** any OpenAI-compatible endpoint (default **Groq free tier**, `openai/gpt-oss-120b`; or Google Gemini or a local
  **Ollama** model) **or** Claude through the official `anthropic` SDK. Switch with environment variables.
  JSON-schema structured outputs with validation, one repair round, bounded retries and rule/template fallbacks.
- **Frontend:** Next.js 16 (App Router) · React 19 · TypeScript. A server-side proxy keeps the API key out of the browser.
- **Tests:** pytest · respx · scripted LLM. 116 tests, no network needed.
- **Measured:** with the real model, routing was 100% correct on the 32 labelled messages (97% strict category accuracy,
  0 fallbacks), at about 2,200 tokens and $0.001 per message ([EVALUATION.md](docs/EVALUATION.md)). The Groq free tier
  allows 100 requests a day (about 50 messages); beyond that the rule fallback takes over.

## Quick start

Prerequisites: Python 3.12+, Node 20+.

```bash
cp .env.example .env                           # set APP_API_KEY, WEBHOOK_SECRET and one LLM option
cp frontend/.env.example frontend/.env.local   # BACKEND_API_KEY must equal APP_API_KEY
```

**Backend** (http://localhost:8001, interactive API docs at `/docs`):

```bash
cd backend
python -m venv .venv
.venv/Scripts/activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements-dev.txt
uvicorn app.main:app --port 8001  # creates and seeds backend/data/app.db on first start
```

**Frontend** (http://localhost:3001):

```bash
cd frontend
npm ci
npm run dev
```

Open the dashboard, type a **reviewer name** in the top bar (it is recorded in the audit trail), pick a labelled
sample in the **Test inbox** and send it. The 6-minute walkthrough is in [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

**Tests and evaluation** (from `backend/`):

```bash
python -m pytest -q                              # 116 tests, offline
python -m eval.run_eval --no-llm                 # rule baseline
python -m eval.run_eval --drafts --pace-s 15     # real LLM (free-tier pacing), rewrites docs/EVALUATION.md
python -m scripts.send_webhook --sample C01 --repeat 2   # signed webhook + duplicate redelivery
```

## Configuration

All settings are environment variables (see [.env.example](.env.example)). The important ones:

| Variable | Default | Purpose |
|---|---|---|
| `APP_API_KEY` | empty (auth off) | dashboard/API key; the Next.js proxy adds it server-side |
| `WEBHOOK_SECRET` | empty (unsigned) | HMAC-SHA256 secret for `/webhooks/*`; **required** when `APP_ENV=production` |
| `LLM_PROVIDER`, `LLM_MODEL` | `openai_compatible`, `openai/gpt-oss-120b` | model selection (`anthropic` also supported) |
| `OPENAI_COMPAT_BASE_URL`, `OPENAI_COMPAT_API_KEY` | Groq URL, empty | OpenAI-compatible endpoint (Groq, Gemini, Ollama…) |
| `MIN_CLASSIFICATION_CONFIDENCE` | `0.6` | below this, escalate (`low_confidence`) |
| `MIN_KNOWLEDGE_SCORE` | `0.35` | below this knowledge coverage, escalate (`no_knowledge`) |
| `STEP_MAX_ATTEMPTS`, `STEP_TIMEOUT_S` | `3`, `90` | bounded retries and timeout per workflow step |
| `MAX_CONCURRENT_WORKFLOWS` | `2` | workflows processed in parallel; bursts wait in `received` (protects free-tier rate limits) |
| `SLA_MINUTES_HIGH/MEDIUM/LOW` | `60/480/1440` | first-response SLA per priority |
| `LEAD_FOLLOW_UP_HOURS`, `SCHEDULER_INTERVAL_S` | `24`, `30` | automatic follow-up reminders |
| `OUTBOUND_MODE` | `sandbox` | `live` sends approved Telegram replies for real; other channels stay in the sandbox |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_POLLING` | empty, `false` | real messaging integration (see below) |
| `ALLOW_FAULT_INJECTION` | `true` | enables the demo's simulated failures; ignored when `APP_ENV=production` |

### Connecting a real Telegram bot (optional)

1. In Telegram, talk to **@BotFather** → `/newbot` → copy the token. This is your own test bot, not a production account.
2. In `.env`: `TELEGRAM_BOT_TOKEN=<token>`, `TELEGRAM_POLLING=true`. Keep `OUTBOUND_MODE=sandbox` to only *receive*,
   or set `OUTBOUND_MODE=live` so **approved** replies are really delivered.
3. Restart the backend and message your bot. The message appears in the inbox within seconds. Long polling needs no
   public URL. For webhook mode, use `POST /webhooks/telegram` with `TELEGRAM_WEBHOOK_SECRET`.

The token is never logged (httpx request logging is disabled and `redact()` masks bot tokens).

## Documentation

| Document | Content |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | components, data model, state machine, routing policy, design decisions |
| [docs/API.md](docs/API.md) | endpoints, webhook signing, payload formats, examples |
| [docs/EVALUATION.md](docs/EVALUATION.md) | classification and routing accuracy on 32 labelled messages (LLM vs rule baseline) |
| [docs/TESTING.md](docs/TESTING.md) | test strategy, acceptance scenarios, security tests |
| [docs/AI_USAGE.md](docs/AI_USAGE.md) | models, prompts, token and cost notes, limitations |
| [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | 3–5 minute demo plan |
| [docs/MILESTONE_1.md](docs/MILESTONE_1.md) | initial milestone: scope, architecture, data sources, task plan |

## Project layout

```
backend/
  app/
    main.py            FastAPI app: webhooks, test inbox, dashboard API, background workers
    config.py          settings (env vars)          models.py   15 tables (SQLAlchemy)
    schemas.py         Pydantic payloads + AI output schemas
    ingest.py          validation → idempotent message/conversation/run creation
    knowledge.py       bilingual BM25 retrieval     prompts.py  versioned prompts + JSON schemas
    security.py        API key, HMAC webhooks, rate limit, log redaction
    scheduler.py       follow-up reminders          seed.py     team, synthetic customers, KB
    services.py        read models + metrics for the dashboard
    channels/          payload parsers, outbound sender (sandbox/Telegram), Telegram poller
    workflow/          engine.py (state machine) · ai.py (LLM calls + safety net) · policy.py (routing, grounding)
                       rules.py (rule classifier fallback)
    llm/               provider adapters (OpenAI-compatible, Anthropic), structured calls, pricing
  data/                knowledge_base.json, sample_messages.json (labelled)
  eval/                run_eval.py, results/*.json
  scripts/             send_webhook.py
  tests/               116 tests
frontend/              Next.js dashboard (proxy route in app/api/backend)
docs/
```

All customer data in this repository is synthetic. Do not connect production accounts without permission.
