"""Idempotent seed: support team, synthetic customers and the knowledge base."""
from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select

from . import db
from .knowledge import invalidate_index
from .models import Customer, KBArticle, TeamMember

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

TEAM = [
    ("tm-lina", "Lina Haddad", "sales"), ("tm-karim", "Karim Nasser", "sales"),
    ("tm-omar", "Omar Saleh", "support"), ("tm-dana", "Dana Yousef", "support"),
    ("tm-sara", "Sara Khalil", "billing"), ("tm-rami", "Rami Aziz", "support_lead"),
]
# Synthetic customers (example.test is a reserved, non-routable domain).
CUSTOMERS = [
    ("cus-ahmad", "Ahmad Odeh", "ahmad.odeh@example.test", "+970590000101", None, "ar"),
    ("cus-maya", "Maya Collins", "maya.collins@example.test", "+970590000102", None, "en"),
    ("cus-hotel", "Yasmin Barakat", "procurement@bluebay-hotel.example.test", "+970590000103", "Blue Bay Hotel", "en"),
    ("cus-nour", "Nour Hamdan", "nour.h@example.test", "+962790000104", None, "ar"),
]


def load_kb() -> list[dict]:
    return json.loads((DATA_DIR / "knowledge_base.json").read_text(encoding="utf-8"))["articles"]


def seed() -> dict[str, int]:
    added = {"team": 0, "customers": 0, "kb": 0}
    with db.SessionLocal() as s:
        for tid, name, role in TEAM:
            if not s.get(TeamMember, tid):
                s.add(TeamMember(id=tid, name=name, role=role))
                added["team"] += 1
        for cid, name, email, phone, company, lang in CUSTOMERS:
            if not s.get(Customer, cid):
                s.add(Customer(id=cid, name=name, email=email, phone=phone, company=company, language=lang))
                added["customers"] += 1
        existing = set(s.scalars(select(KBArticle.id)))
        for a in load_kb():
            if a["id"] not in existing:
                s.add(KBArticle(**{k: a[k] for k in ("id", "kind", "title_en", "title_ar", "body_en", "body_ar",
                                                      "tags")}))
                added["kb"] += 1
        s.commit()
    invalidate_index()
    return added
