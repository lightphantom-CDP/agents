"""Append-only, hash-chained audit ledger. Any edit or deletion breaks verification."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from ..db import Database
from ..models import new_id, utcnow
from .nist import refs_for

GENESIS = "0" * 64


def _entry_hash(prev_hash: str, ts: str, actor: str, action: str, subject: str, detail: str, nist: str) -> str:
    blob = json.dumps([prev_hash, ts, actor, action, subject, detail, nist], separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


class AuditLedger:
    def __init__(self, db: Database):
        self.db = db

    def record(self, actor: str, action: str, subject: str, detail: dict[str, Any] | None = None,
               extra_refs: list[str] | None = None) -> dict[str, Any]:
        refs = sorted(set(refs_for(action)) | set(extra_refs or []))
        with self.db.lock:
            last = self.db.query("SELECT entry_hash FROM audit_ledger ORDER BY seq DESC LIMIT 1")
            prev = last[0]["entry_hash"] if last else GENESIS
            ts = utcnow()
            detail_s = json.dumps(detail or {}, sort_keys=True, default=str)
            nist_s = json.dumps(refs)
            h = _entry_hash(prev, ts, actor, action, subject, detail_s, nist_s)
            entry_id = new_id("aud")
            self.db.execute(
                "INSERT INTO audit_ledger (entry_id, ts, actor, action, subject, detail, nist, prev_hash, entry_hash) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (entry_id, ts, actor, action, subject, detail_s, nist_s, prev, h),
            )
        return {"entry_id": entry_id, "ts": ts, "actor": actor, "action": action, "subject": subject,
                "detail": detail or {}, "nist": refs, "prev_hash": prev, "entry_hash": h}

    def entries(self, subject: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
        if subject:
            rows = self.db.query("SELECT * FROM audit_ledger WHERE subject = ? ORDER BY seq", (subject,))
        else:
            rows = self.db.query("SELECT * FROM audit_ledger ORDER BY seq DESC LIMIT ?", (limit,))
            rows.reverse()
        for r in rows:
            r["detail"] = json.loads(r["detail"])
            r["nist"] = json.loads(r["nist"])
        return rows

    def all_entries(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM audit_ledger ORDER BY seq")
        for r in rows:
            r["nist"] = json.loads(r["nist"])
        return rows

    def verify(self) -> dict[str, Any]:
        rows = self.db.query("SELECT * FROM audit_ledger ORDER BY seq")
        prev = GENESIS
        for r in rows:
            expected = _entry_hash(prev, r["ts"], r["actor"], r["action"], r["subject"], r["detail"], r["nist"])
            if r["prev_hash"] != prev or r["entry_hash"] != expected:
                return {"valid": False, "entries": len(rows), "broken_at": r["entry_id"], "seq": r["seq"]}
            prev = r["entry_hash"]
        return {"valid": True, "entries": len(rows), "head": prev}
