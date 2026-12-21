"""Test fixtures: isolated SQLite per test, no network, and a scripted LLM.

Environment variables override the developer's .env so tests never use a real key, never sign with a
real secret and never call a real channel.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

os.environ.update({
    "APP_ENV": "test", "APP_API_KEY": "", "WEBHOOK_SECRET": "", "LLM_PROVIDER": "mock",
    "OPENAI_COMPAT_API_KEY": "", "ANTHROPIC_API_KEY": "", "TELEGRAM_BOT_TOKEN": "", "TELEGRAM_POLLING": "false",
    "TELEGRAM_WEBHOOK_SECRET": "", "OUTBOUND_MODE": "sandbox", "ALLOW_FAULT_INJECTION": "true",
    "STEP_RETRY_BACKOFF_S": "0", "SCHEDULER_INTERVAL_S": "3600", "RATE_LIMIT_PER_MINUTE": "1000",
})

from app import db  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.knowledge import invalidate_index  # noqa: E402
from app.llm import MockProvider  # noqa: E402
from app.security import rate_limiter  # noqa: E402
from app.seed import seed  # noqa: E402
from app.workflow.rules import classify_rules  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
SAMPLES = {m["id"]: m for m in json.loads((DATA / "sample_messages.json").read_text(encoding="utf-8"))["messages"]}


@pytest.fixture(autouse=True)
def isolated_db(tmp_path):
    get_settings.cache_clear()
    db.reset_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    db.init_db()
    seed()
    invalidate_index()
    rate_limiter.reset()
    yield
    get_settings.cache_clear()


@pytest.fixture
def settings():
    return get_settings()


def _between(text: str, start: str, end: str) -> str:
    return text.split(start, 1)[1].split(end, 1)[0].strip()


def labelled_classification(user: str) -> dict:
    """Scripted model: returns the hand label for known sample messages, rules for anything else."""
    text = _between(user, "<customer_message>", "</customer_message>")
    out = classify_rules(text).model_dump()
    for m in SAMPLES.values():
        if m["text"].strip() == text:
            lab = m["label"]
            out.update(category=lab["category"], intent=lab["intent"], sentiment=lab["sentiment"],
                       urgency=lab["urgency"], confidence=0.9)
    return out


def grounded_draft(user: str) -> dict:
    """Scripted model: answers by quoting the first knowledge article and citing it."""
    knowledge = _between(user, "<knowledge>", "</knowledge>")
    m = re.match(r"\[([A-Z0-9-]+)\][^\n]*\n(.+?)(?:\n\n|$)", knowledge, re.S)
    if not m:
        return {"reply": "Thank you for your message. A colleague will follow up shortly.", "cited_article_ids": [],
                "needs_human": True, "needs_human_reason": "no article", }
    arabic = bool(re.search(r"[؀-ۿ]", m.group(2)))
    intro = "شكراً لتواصلك. " if arabic else "Thanks for reaching out. "
    return {"reply": intro + m.group(2), "cited_article_ids": [m.group(1)], "needs_human": False,
            "needs_human_reason": None}


def make_llm(classify=None, draft=None) -> MockProvider:
    return MockProvider(provider_name="mock", model="mock", handlers={
        "classify_message": classify or (lambda s, u, n: labelled_classification(u)),
        "draft_reply": draft or (lambda s, u, n: grounded_draft(u)),
    })


@pytest.fixture
def llm() -> MockProvider:
    return make_llm()


def sample(sample_id: str, **overrides) -> dict:
    m = SAMPLES[sample_id]
    body = {"channel": m["channel"], "sender": m["sender"], "text": m["text"], "event_id": f"evt-{sample_id}"}
    if m.get("subject"):
        body["subject"] = m["subject"]
    body.update(overrides)
    return body
