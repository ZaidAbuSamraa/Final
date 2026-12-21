# API

Base URL `http://localhost:8001`. Interactive OpenAPI docs: **`/docs`** (Swagger UI) and `/openapi.json`.

- Dashboard endpoints (`/api/*`, except `/api/health`) require `X-API-Key: <APP_API_KEY>` when the key is set. The
  Next.js proxy (`/api/backend/*` on :3001) adds it server-side.
- Errors are JSON: `{"detail": "..."}` or, for validation errors (422), a list of `{loc, msg, type}`.
- Every response carries `X-Request-ID` (also in the server log line).
- Human actions take a `reviewer` (2–80 chars), which is recorded in the audit trail.

## Inbound

### Webhook signing

Integrations sign the **raw body**:

```
X-Webhook-Timestamp: 1797838635                       (unix seconds, must be within 300 s)
X-Webhook-Signature: sha256=<hex HMAC-SHA256(WEBHOOK_SECRET, "<timestamp>.<raw body>")>
```

Missing, stale or invalid signature → `401`. With `WEBHOOK_SECRET` empty, signing is off (local development only;
refused when `APP_ENV=production`). Example in Python: `app.security.sign(secret, timestamp, body)`;
`scripts/send_webhook.py` signs for you.

### `POST /webhooks/{channel}` → `202`

`channel` ∈ `generic`, `email`, `whatsapp`, `telegram`. Limits: 64 KB body, per-client rate limit
(`RATE_LIMIT_PER_MINUTE`). The response comes back immediately; the workflow runs in the background.

Response (`IngestResult`):

```json
{"duplicate": false, "message_id": "6981a7703ac8448d", "conversation_id": "a2627fbc198c4c2f",
 "run_id": "a4f1a7e442ed44ff", "webhook_event_id": "49aa84cb87544c28", "duplicate_count": 0}
```

A redelivery with the same idempotency key returns `"duplicate": true`, the **original** IDs and the number of
duplicates seen. No new message or workflow is created.

| Channel | Payload | Idempotency key |
|---|---|---|
| `generic` (web forms, chat widgets) | `{"event_id": "evt-100", "channel": "web_form", "sender": {"name": "Maya", "email": "maya@example.test"}, "subject": null, "text": "Where is my order ST-10233?"}` | `{channel}:{event_id}` |
| `email` (mock inbound-email gateway) | `{"message_id": "<abc@mail.example.test>", "from": {"name": "Chris", "email": "chris@example.test"}, "subject": "Return", "text": "..."}` | `email:{message_id}` |
| `whatsapp` (WhatsApp Cloud API shape, mock) | `{"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {"contacts": [...], "messages": [{"from": "970…", "id": "wamid.ABC", "type": "text", "text": {"body": "..."}}]}}]}]}` | `whatsapp:{message id}` |
| `telegram` (Bot API `Update`, webhook mode) | `{"update_id": 5001, "message": {"chat": {"id": 900000001}, "from": {...}, "text": "..."}}`; verified with `X-Telegram-Bot-Api-Secret-Token` | `telegram:{update_id}` |

Validation: `sender` needs at least one of `email` / `phone` / `telegram_chat_id`; `text` 1–4000 chars; `event_id`
`[A-Za-z0-9._:@<>+=/-]`, max 120; unknown fields are rejected. WhatsApp status callbacks and Telegram updates without
text return `200 {"ignored": true}`.

### `POST /api/test-inbox` → `202`

Dashboard test inbox: the same pipeline without a signature.

```json
{"channel": "email", "sender": {"name": "Brian", "email": "b.walsh@example.test"}, "subject": "Order",
 "text": "Order ST-10488 is late...", "event_id": "demo-1", "simulate_failure": null}
```

`event_id` is optional (reuse one to demonstrate duplicates). `simulate_failure` ∈ `llm`, `knowledge`, `crm`, `send`
(only when `ALLOW_FAULT_INJECTION=true` and not production; otherwise `403`).

`GET /api/test-inbox/samples` returns the 32 labelled synthetic messages (text, sender, gold label).

## Inbox and conversations

| Method | Path | Notes |
|---|---|---|
| GET | `/api/conversations?status=&category=&channel=&priority=&state=&q=&limit=25&offset=0` | `{total, items[]}`: customer (masked), last message, latest run, classification, SLA |
| GET | `/api/conversations/{id}` | thread, runs (classification, retrieved articles, drafts, events, outbound, LLM calls), lead, audit |
| POST | `/api/conversations/{id}/assign` | `{"reviewer", "assigned_to": "tm-omar"}` |
| POST | `/api/conversations/{id}/close` | `{"reviewer"}` |

## Approvals

| Method | Path | Body | Result |
|---|---|---|---|
| GET | `/api/approvals` | | runs in `awaiting_approval` or `escalated`, highest priority first, with the pending draft |
| POST | `/api/drafts/{id}/approve` | `{"reviewer", "body"?: edited text, "note"?}` | `approved`, then sent in the background. An edited body creates a new human version |
| POST | `/api/drafts/{id}/reject` | `{"reviewer", "note"}` (note required) | run → `escalated` (`draft_rejected_by_reviewer`) |
| POST | `/api/runs/{id}/drafts` | `{"reviewer", "body"}` | a human-written draft (pending) |

Approving a draft that is not pending, or a run that is not waiting, returns `409`.

## Workflows

| Method | Path | Notes |
|---|---|---|
| GET | `/api/workflows?state=&limit=` | runs with state, route, reasons, retries, last event, failed step and error |
| POST | `/api/runs/{id}/retry` | `{"reviewer"}`: only for `failed` runs, resumes from the failed step (`{"resumed_step": "crm"}`), else `409` |
| GET | `/api/webhook-events` | deliveries: idempotency key, source, signature verified, duplicate count |

## CRM

| Method | Path | Notes |
|---|---|---|
| GET | `/api/leads` | leads with owner, score, reminders |
| PATCH | `/api/leads/{id}` | `{"reviewer", "status"?: new/contacted/qualified/proposal/won/lost, "assigned_to"?, "note"?}`; won/lost cancels open reminders |
| POST | `/api/leads/{id}/reminders` | `{"reviewer", "due_in_minutes": 1–86400, "note"}` → `201` |
| POST | `/api/reminders/{id}` | `{"reviewer", "action": "done" \| "snooze" \| "cancel", "snooze_minutes"}` |
| GET | `/api/reminders?status=` | reminders with their lead |
| POST | `/api/scheduler/run` | run the reminder check now (it also runs every `SCHEDULER_INTERVAL_S`) → `{"reminders_due": [ids]}` |

## Knowledge, metrics, meta

| Method | Path | Notes |
|---|---|---|
| GET | `/api/kb` | all articles (EN + AR) |
| GET | `/api/kb/search?q=` | top-5 hits with BM25 score and coverage |
| GET | `/api/metrics` | volumes, categories, languages, states, escalation rate and reasons, review outcomes, avg. time to draft/reply, SLA breaches, duplicates, failures, leads, LLM usage per purpose (calls, success rate, tokens, latency, cost) |
| GET | `/api/stats/counters` | navigation badges: approvals, failed, reminders due |
| GET | `/api/meta` | business, enums, team, routing policy, prompt versions, model, thresholds, integrations |
| GET | `/api/health` | public: status, environment, model, whether auth and signing are on (no secrets) |

## curl examples

```bash
# signed generic webhook (bash; set SECRET to WEBHOOK_SECRET)
BODY='{"event_id":"evt-1","channel":"web_form","sender":{"email":"maya@example.test"},"text":"Where is order ST-10233?"}'
TS=$(date +%s)
SIG="sha256=$(printf '%s.%s' "$TS" "$BODY" | openssl dgst -sha256 -hmac "$SECRET" -hex | cut -d' ' -f2)"
curl -X POST localhost:8001/webhooks/generic -H "Content-Type: application/json" \
     -H "X-Webhook-Timestamp: $TS" -H "X-Webhook-Signature: $SIG" -d "$BODY"

# approval queue
curl localhost:8001/api/approvals -H "X-API-Key: $APP_API_KEY"
```
