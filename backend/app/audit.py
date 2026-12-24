"""Business audit trail helper (who did what, when)."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from .models import AuditLog


def audit(session: Session, actor: str, action: str, entity_type: str, entity_id: str, **details: Any) -> None:
    session.add(AuditLog(actor=actor[:80], action=action, entity_type=entity_type, entity_id=entity_id,
                         details={k: v for k, v in details.items() if v is not None}))
