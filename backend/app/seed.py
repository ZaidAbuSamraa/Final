"""Seed the internal catalog from data/seed_catalog.json (idempotent).

Run:  python -m app.seed            (upsert)
      python -m app.seed --reset    (drop catalog rows first)

`last_updated` values are stored relative to *today* (days_ago) so the stale/fresh mix used
in demos and tests stays the same no matter when the project is run.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete

from . import db
from .models import CatalogProduct

SEED_FILE = Path(__file__).resolve().parent.parent / "data" / "seed_catalog.json"


def load_seed() -> list[dict]:
    return json.loads(SEED_FILE.read_text(encoding="utf-8"))["products"]


def seed(reset: bool = False) -> int:
    db.init_db()
    now = datetime.now(timezone.utc)
    items = load_seed()
    with db.SessionLocal() as session:
        if reset:
            session.execute(delete(CatalogProduct))
        for item in items:
            row = session.get(CatalogProduct, item["sku"]) or CatalogProduct(sku=item["sku"])
            row.name = item["name"]
            row.name_ar = item.get("name_ar")
            row.brand = item.get("brand")
            row.category = item["category"]
            row.price = item.get("price")
            row.currency = item["currency"]
            row.stock = item.get("stock")
            row.rating = item.get("rating")
            row.specs = item.get("specs", {})
            row.tags = item.get("tags", [])
            row.last_updated = now - timedelta(days=item.get("days_ago", 1))
            session.add(row)
        session.commit()
    return len(items)


if __name__ == "__main__":
    count = seed(reset="--reset" in sys.argv)
    print(f"seeded {count} catalog products")
