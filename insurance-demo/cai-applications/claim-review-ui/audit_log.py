"""
Append-only JSON Lines audit trail for the MediShield claim review UI.

Two files are written under MEDISHIELD_AUDIT_DIR (default: <app dir>/audit):
  reviews.jsonl          — one record per /api/chat or /api/review request
  workflow_events.jsonl  — the Agent Studio events for each trace_id the UI started

Forward both files to your SIEM, or read them with scripts/detect_audit_anomalies.py.
Writing never raises: an audit failure is printed and the review continues.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

_LOCK = threading.Lock()

# CAI Applications sit behind an authenticating proxy. Set AUDIT_USER_HEADER if
# your workbench forwards the signed-in user under a different header name.
_DEFAULT_USER_HEADERS = ("Remote-User", "X-Forwarded-User", "X-Remote-User")


def audit_dir(default_root: Path) -> Path:
    override = os.getenv("MEDISHIELD_AUDIT_DIR", "").strip()
    return Path(override).expanduser() if override else default_root / "audit"


def enabled() -> bool:
    return os.getenv("MEDISHIELD_AUDIT", "true").strip().lower() not in ("0", "false", "no", "off")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def new_review_id() -> str:
    return f"rev-{uuid.uuid4().hex[:12]}"


def prompt_fingerprint(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]


def requester(headers: Mapping[str, str]) -> str:
    custom = os.getenv("AUDIT_USER_HEADER", "").strip()
    names = (custom,) if custom else _DEFAULT_USER_HEADERS
    for name in names:
        value = (headers.get(name) or "").strip()
        if value:
            return value
    return "anonymous"


def source_ip(headers: Mapping[str, str], remote_addr: str | None) -> str:
    forwarded = (headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    return forwarded or (remote_addr or "")


def _append(path: Path, record: dict[str, Any]) -> None:
    line = json.dumps(record, default=str, ensure_ascii=False)
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


def write_review(directory: Path, record: dict[str, Any]) -> None:
    if not enabled():
        return
    try:
        _append(directory / "reviews.jsonl", record)
    except OSError as exc:
        print(f"WARN: audit write failed ({directory}/reviews.jsonl): {exc}")


def write_trace_events(
    directory: Path,
    review_id: str,
    trace_id: str,
    events: list[dict[str, Any]],
) -> None:
    if not enabled() or not trace_id:
        return
    record = {
        "timestamp": utc_now(),
        "event_type": "workflow_trace",
        "review_id": review_id,
        "trace_id": trace_id,
        "event_count": len(events),
        "event_types": [str(e.get("type", "?")) for e in events],
        "events": events,
    }
    try:
        _append(directory / "workflow_events.jsonl", record)
    except OSError as exc:
        print(f"WARN: audit write failed ({directory}/workflow_events.jsonl): {exc}")
