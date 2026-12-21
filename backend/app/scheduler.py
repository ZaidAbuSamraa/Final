"""Background jobs: lead follow-up reminders becoming due (runs every SCHEDULER_INTERVAL_S)."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from sqlalchemy import select

from . import db
from .audit import audit
from .models import Reminder, utcnow

log = logging.getLogger("support_automation.scheduler")


def run_due_reminders(now: datetime | None = None) -> list[str]:
    """Mark pending reminders whose time has come as due (shown in the dashboard). Returns their ids."""
    now = now or utcnow()
    with db.SessionLocal() as s:
        due = s.scalars(select(Reminder).where(Reminder.status == "pending", Reminder.due_at <= now)).all()
        for r in due:
            r.status, r.notified_at = "due", now
            audit(s, "scheduler", "reminder_due", "reminder", r.id, lead_id=r.lead_id, due_at=r.due_at.isoformat())
        s.commit()
        return [r.id for r in due]


async def scheduler_loop(interval_s: float, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            fired = run_due_reminders()
            if fired:
                log.info("reminders due: %d", len(fired))
        except Exception:  # keep the loop alive; the error is logged
            log.exception("scheduler iteration failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval_s)
        except TimeoutError:
            pass
