"""Send a signed test webhook, the way an integration (web form, email gateway, WhatsApp) would.

Usage (from backend/, the API running on :8001):
    python -m scripts.send_webhook --sample C01                 # a labelled sample as a generic webhook
    python -m scripts.send_webhook --sample C01 --repeat 3      # redeliver: the 2nd and 3rd are ignored as duplicates
    python -m scripts.send_webhook --channel email --text "Where is order ST-10233?"
    python -m scripts.send_webhook --sample R01 --bad-signature  # expect 401

The secret is read from WEBHOOK_SECRET in .env (never printed). Only synthetic data is sent.
"""
from __future__ import annotations

import argparse
import json
import time
import uuid

import httpx

from app.config import get_settings
from app.security import sign
from app.seed import DATA_DIR


def build(args) -> tuple[str, dict]:
    sample = None
    if args.sample:
        sample = {m["id"]: m for m in json.loads((DATA_DIR / "sample_messages.json").read_text(encoding="utf-8"))
                  ["messages"]}[args.sample]
    text = args.text or (sample["text"] if sample else "Hello, do you deliver to Nablus?")
    sender = sample["sender"] if sample else {"name": "Webhook Test", "email": "webhook.test@example.test"}
    event_id = args.event_id or f"cli-{uuid.uuid4().hex[:10]}"
    if args.channel == "email":
        return "email", {"message_id": f"<{event_id}@mail.example.test>",
                         "from": {"name": sender.get("name"), "email": sender.get("email", "webhook.test@example.test")},
                         "subject": (sample or {}).get("subject") or "Question", "text": text}
    if args.channel == "whatsapp":
        phone = (sender.get("phone") or "+970590009999").lstrip("+")
        return "whatsapp", {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {
            "contacts": [{"profile": {"name": sender.get("name", "Customer")}, "wa_id": phone}],
            "messages": [{"from": phone, "id": f"wamid.{event_id}", "timestamp": str(int(time.time())),
                          "type": "text", "text": {"body": text}}]}}]}]}
    return "generic", {"event_id": event_id, "channel": (sample or {}).get("channel", "web_form"),
                       "sender": sender, "subject": (sample or {}).get("subject"), "text": text}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://localhost:8001")
    p.add_argument("--channel", choices=["generic", "email", "whatsapp"], default="generic")
    p.add_argument("--sample", help="sample ID from data/sample_messages.json, e.g. C01")
    p.add_argument("--text")
    p.add_argument("--event-id")
    p.add_argument("--repeat", type=int, default=1, help="deliver the same event N times (idempotency demo)")
    p.add_argument("--bad-signature", action="store_true")
    args = p.parse_args()
    if args.repeat > 1 and not args.event_id:
        args.event_id = f"cli-{uuid.uuid4().hex[:10]}"
    secret = get_settings().webhook_secret
    route, payload = build(args)
    body = json.dumps(payload, ensure_ascii=False).encode()
    for i in range(args.repeat):
        ts = str(int(time.time()))
        headers = {"Content-Type": "application/json", "X-Webhook-Timestamp": ts}
        if secret:
            headers["X-Webhook-Signature"] = sign("wrong-secret" if args.bad_signature else secret, ts, body)
        r = httpx.post(f"{args.url}/webhooks/{route}", content=body, headers=headers, timeout=30)
        print(f"delivery {i + 1}: HTTP {r.status_code} {r.text}")


if __name__ == "__main__":
    main()
