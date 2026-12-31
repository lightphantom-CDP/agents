"""Analyst sessions. A session is the unit of granular containment."""

from __future__ import annotations

from typing import Any

from ..db import Database
from ..models import new_id, utcnow


class SessionService:
    def __init__(self, db: Database):
        self.db = db

    def create(self, user_id: str, role: str, assigned_company_ids: list[str], purpose: str = "due_diligence",
               session_id: str | None = None) -> dict[str, Any]:
        session = {
            "session_id": session_id or new_id("ses"),
            "user_id": user_id,
            "role": role,
            "assigned_company_ids": assigned_company_ids,
            "purpose": purpose,
            "status": "active",
            "created_at": utcnow(),
            "updated_at": utcnow(),
        }
        self.db.put("sessions", session["session_id"], session)
        return session

    def get(self, session_id: str) -> dict[str, Any] | None:
        return self.db.get("sessions", session_id)

    def list(self) -> list[dict[str, Any]]:
        return [s for s in self.db.all("sessions") if s.get("purpose") != "regression"]
