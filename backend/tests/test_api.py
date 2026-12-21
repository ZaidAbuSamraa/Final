"""HTTP API: webhooks (signature, validation, idempotency), access control, approval flow, CRM endpoints."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import get_settings
from app.security import sign
from app.workflow.engine import WorkflowEngine
from tests.conftest import make_llm, sample

KEY = "test-api-key"
SECRET = "test-webhook-secret"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("APP_API_KEY", KEY)
    monkeypatch.setenv("WEBHOOK_SECRET", SECRET)
    get_settings.cache_clear()
    with TestClient(main.app) as c:
        c.app.state.engine = WorkflowEngine(get_settings(), make_llm())
        c.headers["X-API-Key"] = KEY
        yield c


def signed(body: dict, secret: str = SECRET, ts: int | None = None) -> tuple[bytes, dict]:
    raw = json.dumps(body, ensure_ascii=False).encode()
    ts = ts or int(time.time())
    return raw, {"X-Webhook-Timestamp": str(ts), "X-Webhook-Signature": sign(secret, str(ts), raw),
                 "Content-Type": "application/json"}


GENERIC = {"event_id": "evt-100", "channel": "web_form", "sender": {"name": "Maya", "email": "maya@example.test"},
           "text": "Where is my order ST-10233? I ordered on Sunday."}


def test_health_is_public_and_hides_secrets(client):
    r = client.get("/api/health", headers={"X-API-Key": ""})
    assert r.status_code == 200 and r.json()["auth_required"] is True
    assert SECRET not in r.text and KEY not in r.text


def test_dashboard_requires_the_api_key(client):
    assert client.get("/api/conversations", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/api/conversations").status_code == 200


def test_signed_webhook_is_processed_end_to_end(client):
    raw, headers = signed(GENERIC)
    r = client.post("/webhooks/generic", content=raw, headers=headers)
    assert r.status_code == 202 and not r.json()["duplicate"]
    conv = client.get(f"/api/conversations/{r.json()['conversation_id']}").json()
    run = conv["runs"][0]
    assert run["state"] == "awaiting_approval" and run["classification"]["intent"] == "order_status"
    assert run["retrieved"][0]["id"] == "FAQ-TRACK-01"
    assert [e["step"] for e in run["events"]] == ["receive", "classify", "retrieve", "crm", "draft"]
    assert conv["customer"]["email"] != "maya@example.test"  # masked in the API


@pytest.mark.parametrize("mutate,status", [
    (lambda h: h.pop("X-Webhook-Signature"), 401),
    (lambda h: h.update({"X-Webhook-Signature": "sha256=" + "0" * 64}), 401),
    (lambda h: h.update({"X-Webhook-Timestamp": str(int(time.time()) - 3600)}), 401),
])
def test_webhook_signature_is_enforced(client, mutate, status):
    raw, headers = signed(GENERIC)
    mutate(headers)
    assert client.post("/webhooks/generic", content=raw, headers=headers).status_code == status


def test_tampered_body_is_rejected(client):
    raw, headers = signed(GENERIC)
    assert client.post("/webhooks/generic", content=raw.replace(b"ST-10233", b"ST-99999"),
                       headers=headers).status_code == 401


def test_duplicate_webhook_returns_the_original_run(client):
    raw, headers = signed(GENERIC)
    first = client.post("/webhooks/generic", content=raw, headers=headers).json()
    raw2, headers2 = signed(GENERIC)  # a redelivery has a new timestamp/signature, same event id
    second = client.post("/webhooks/generic", content=raw2, headers=headers2).json()
    assert second["duplicate"] and second["run_id"] == first["run_id"] and second["duplicate_count"] == 1
    assert client.get("/api/conversations").json()["total"] == 1
    events = client.get("/api/webhook-events").json()
    assert events[0]["duplicate_count"] == 1 and events[0]["signature_checked"]
    assert client.get("/api/metrics").json()["duplicates_ignored"] == 1


@pytest.mark.parametrize("payload", [
    {**GENERIC, "text": ""},
    {**GENERIC, "text": "x" * 4001},
    {**GENERIC, "channel": "fax"},
    {**GENERIC, "event_id": "bad id with spaces!"},
    {**GENERIC, "sender": {"name": "No contact"}},
    {**GENERIC, "sender": {"email": "not-an-email"}},
])
def test_invalid_payloads_are_rejected(client, payload):
    raw, headers = signed(payload)
    assert client.post("/webhooks/generic", content=raw, headers=headers).status_code == 422


def test_malformed_json_is_rejected(client):
    raw, headers = signed(GENERIC)
    raw = b"{not json"
    headers["X-Webhook-Signature"] = sign(SECRET, headers["X-Webhook-Timestamp"], raw)
    assert client.post("/webhooks/generic", content=raw, headers=headers).status_code == 422


def test_email_and_whatsapp_mock_payloads(client):
    email = {"message_id": "<abc123@mail.example.test>", "from": {"name": "Chris", "email": "chris@example.test"},
             "subject": "Return", "text": "I bought the doorbell 5 days ago, can I return it?"}
    raw, headers = signed(email)
    assert client.post("/webhooks/email", content=raw, headers=headers).status_code == 202
    wa = {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {
        "contacts": [{"profile": {"name": "Rana"}, "wa_id": "970590001005"}],
        "messages": [{"from": "970590001005", "id": "wamid.ABC", "timestamp": "1700000000", "type": "text",
                      "text": {"body": "جرس الباب بالفيديو متوفر عندكم؟"}}]}}]}]}
    raw, headers = signed(wa)
    assert client.post("/webhooks/whatsapp", content=raw, headers=headers).status_code == 202
    status_only = {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {
        "statuses": [{"id": "wamid.X", "status": "delivered"}]}}]}]}
    raw, headers = signed(status_only)
    r = client.post("/webhooks/whatsapp", content=raw, headers=headers)
    assert r.status_code == 200 and r.json()["ignored"]
    channels = {c["channel"] for c in client.get("/api/conversations").json()["items"]}
    assert channels == {"email", "whatsapp"}


def test_telegram_webhook_requires_its_secret_token(client):
    update = {"update_id": 5001, "message": {"message_id": 1, "chat": {"id": 900000001, "type": "private"},
                                             "from": {"id": 900000001, "first_name": "Sam"}, "text": "hello"}}
    assert client.post("/webhooks/telegram", json=update).status_code == 401


def test_full_approval_flow_over_http(client):
    r = client.post("/api/test-inbox", json=sample("R03")).json()
    queue = client.get("/api/approvals").json()
    item = next(i for i in queue if i["run"]["id"] == r["run_id"])
    assert item["draft"]["status"] == "pending" and item["draft"]["citations"]
    assert client.get("/api/stats/counters").json()["approvals"] == 1

    ok = client.post(f"/api/drafts/{item['draft']['id']}/approve", json={"reviewer": "Dana"})
    assert ok.status_code == 200
    detail = client.get(f"/api/conversations/{r['conversation_id']}").json()
    run = detail["runs"][0]
    assert run["state"] == "sent" and run["outbound"][0]["sandbox"] and run["outbound"][0]["status"] == "sent"
    assert detail["messages"][-1]["direction"] == "outbound"
    assert {"draft_approved", "reply_sent"} <= {a["action"] for a in detail["audit"]}
    again = client.post(f"/api/drafts/{item['draft']['id']}/approve", json={"reviewer": "Dana"})
    assert again.status_code == 409


def test_approval_needs_a_reviewer_name(client):
    r = client.post("/api/test-inbox", json=sample("R05")).json()
    draft = client.get("/api/approvals").json()[0]["draft"]
    assert client.post(f"/api/drafts/{draft['id']}/approve", json={"reviewer": ""}).status_code == 422
    assert client.post(f"/api/drafts/{draft['id']}/approve", json={}).status_code == 422
    assert r["run_id"]


def test_failed_step_retry_over_http(client):
    r = client.post("/api/test-inbox", json=sample("S03", simulate_failure="crm")).json()
    wf = client.get("/api/workflows", params={"state": "failed"}).json()
    assert wf[0]["id"] == r["run_id"] and wf[0]["failed_step"] == "crm" and wf[0]["retries"] == 2
    assert client.get("/api/stats/counters").json()["failed"] == 1
    res = client.post(f"/api/runs/{r['run_id']}/retry", json={"reviewer": "Omar"})
    assert res.json()["resumed_step"] == "crm"
    assert client.get("/api/workflows").json()[0]["state"] == "awaiting_approval"
    assert client.post(f"/api/runs/{r['run_id']}/retry", json={"reviewer": "Omar"}).status_code == 409


def test_fault_injection_can_be_disabled(client, monkeypatch):
    monkeypatch.setenv("ALLOW_FAULT_INJECTION", "false")
    get_settings.cache_clear()
    assert client.post("/api/test-inbox", json=sample("S03", simulate_failure="crm")).status_code == 403


def test_leads_and_reminders_api(client):
    client.post("/api/test-inbox", json=sample("S01"))
    lead = client.get("/api/leads").json()[0]
    assert lead["status"] == "new" and lead["reminders"][0]["status"] == "pending"
    r = client.post(f"/api/leads/{lead['id']}/reminders", json={"reviewer": "Lina", "due_in_minutes": 1,
                                                                "note": "Call about the quote"})
    assert r.status_code == 201
    upd = client.patch(f"/api/leads/{lead['id']}", json={"reviewer": "Lina", "status": "qualified"}).json()
    assert upd["status"] == "qualified"
    assert client.patch(f"/api/leads/{lead['id']}", json={"reviewer": "Lina", "status": "bogus"}).status_code == 422
    rem_id = r.json()["id"]
    done = client.post(f"/api/reminders/{rem_id}", json={"reviewer": "Lina", "action": "done"}).json()
    assert done["status"] == "done"
    assert client.post(f"/api/reminders/{rem_id}", json={"reviewer": "Lina", "action": "done"}).status_code == 409
    won = client.patch(f"/api/leads/{lead['id']}", json={"reviewer": "Lina", "status": "won"}).json()
    assert all(x["status"] in ("done", "cancelled") for x in won["reminders"])


def test_samples_metrics_kb_and_meta(client):
    samples = client.get("/api/test-inbox/samples").json()
    assert len(samples) >= 20 and all(s["label"]["category"] for s in samples)
    for sid in ("S01", "C01", "R01"):
        client.post("/api/test-inbox", json=sample(sid))
    m = client.get("/api/metrics").json()
    assert m["messages"] == 3 and m["by_category"]["complaint"] == 1 and "llm" in m
    assert m["escalation_rate"] == pytest.approx(1 / 3, abs=0.01)
    assert client.get("/api/kb/search", params={"q": "warranty thermostat"}).json()[0]["id"] in (
        "POL-WAR-01", "PRD-THERM-01")
    meta = client.get("/api/meta").json()
    assert meta["outbound_mode"] == "sandbox" and len(meta["team"]) == 6 and meta["prompts"]


def test_conversation_filters(client):
    client.post("/api/test-inbox", json=sample("C01"))
    client.post("/api/test-inbox", json=sample("R01"))
    assert client.get("/api/conversations", params={"priority": "high"}).json()["total"] == 1
    assert client.get("/api/conversations", params={"category": "support_request"}).json()["total"] == 1
    assert client.get("/api/conversations", params={"q": "ST-10233"}).json()["total"] == 1
    assert client.get("/api/conversations", params={"priority": "urgent"}).status_code == 422


def test_rate_limit(client, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "3")
    get_settings.cache_clear()
    codes = [client.post("/api/test-inbox", json=sample("R01", event_id=f"rl-{i}")).status_code for i in range(5)]
    assert codes[:3] == [202] * 3 and codes[3] == 429


def test_production_refuses_unsigned_webhooks(client, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("WEBHOOK_SECRET", "")
    get_settings.cache_clear()
    raw = json.dumps(GENERIC).encode()
    assert client.post("/webhooks/generic", content=raw).status_code == 401
