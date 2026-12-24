"""Synthetic brands. Seeding is idempotent and never overwrites changes made in the dashboard."""
from __future__ import annotations

import json

from . import db
from .config import BACKEND_DIR
from .models import Brand

DATA_DIR = BACKEND_DIR / "data"


def seed() -> int:
    created = 0
    with db.SessionLocal() as s:
        for row in json.loads((DATA_DIR / "brands.json").read_text(encoding="utf-8")):
            if s.get(Brand, row["id"]) is None:
                s.add(Brand(**row, is_synthetic=True))
                created += 1
        s.commit()
    return created
