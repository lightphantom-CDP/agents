"""Forward LII security events to a customer-owned Wazuh deployment.

Transports (either or both):

* **JSON log file** tailed by a Wazuh agent (``<localfile><log_format>json</log_format>``). Lowest
  coupling: works when the customer only allows agent-based collection.
* **Syslog** (TCP or UDP) to the Wazuh manager's remote syslog listener. Lines are prefixed with
  ``lii-security:`` so the custom decoder in ``siem/wazuh/decoders/lii_decoders.xml`` can extract the
  JSON payload.

Every event is recorded in the ``siem_outbox`` collection with its delivery status so undelivered
alerts can be retried and delivery itself is auditable.
"""

from __future__ import annotations

import json
import logging
import socket
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..db import Database
from ..models import new_id, utcnow

log = logging.getLogger(__name__)

SYSLOG_TAG = "lii-security"
FACILITY_LOCAL4 = 20
SYSLOG_SEVERITY = {"info": 6, "low": 5, "medium": 4, "high": 3, "critical": 2}
WAZUH_LEVEL = {"info": 3, "low": 5, "medium": 8, "high": 12, "critical": 14}


class WazuhForwarder:
    def __init__(self, db: Database, log_path: str = "", syslog_host: str = "", syslog_port: int = 514,
                 protocol: str = "tcp", hostname: str = "lii-backend"):
        self.db = db
        self.log_path = Path(log_path) if log_path else None
        self.syslog_host = syslog_host
        self.syslog_port = syslog_port
        self.protocol = protocol.lower()
        self.hostname = hostname
        self._lock = threading.Lock()

    @property
    def transports(self) -> list[str]:
        out = []
        if self.log_path:
            out.append(f"file:{self.log_path}")
        if self.syslog_host:
            out.append(f"syslog-{self.protocol}:{self.syslog_host}:{self.syslog_port}")
        return out

    def build_event(self, event_type: str, severity: str, payload: dict[str, Any], nist: list[str] | None = None) -> dict[str, Any]:
        return {
            "timestamp": utcnow(),
            "integration": "lii",
            "app": "leo-investment-intelligence",
            "lii": {
                "event_id": new_id("evt"),
                "event_type": event_type,
                "severity": severity,
                "level": WAZUH_LEVEL.get(severity, 3),
                "nist": nist or [],
                **payload,
            },
        }

    def emit(self, event_type: str, severity: str, payload: dict[str, Any], nist: list[str] | None = None) -> dict[str, Any]:
        event = self.build_event(event_type, severity, payload, nist)
        record = {"id": event["lii"]["event_id"], "created_at": event["timestamp"], "event": event,
                  "deliveries": [], "delivered": False, "attempts": 0}
        self._deliver(record)
        return record

    def retry_pending(self) -> int:
        count = 0
        for record in self.db.all("siem_outbox"):
            if not record["delivered"]:
                self._deliver(record)
                count += int(record["delivered"])
        return count

    def outbox(self, limit: int = 200) -> list[dict[str, Any]]:
        return self.db.all("siem_outbox")[-limit:]

    # ------------------------------------------------------------------ transports

    def _deliver(self, record: dict[str, Any]) -> None:
        event = record["event"]
        line = json.dumps(event, separators=(",", ":"), sort_keys=True, default=str)
        results = []
        if self.log_path:
            results.append(self._to_file(line))
        if self.syslog_host:
            results.append(self._to_syslog(line, event["lii"]["severity"]))
        record["attempts"] += 1
        record["deliveries"] = results
        record["delivered"] = bool(results) and all(r["ok"] for r in results)
        self.db.put("siem_outbox", record["id"], record)

    def _to_file(self, line: str) -> dict[str, Any]:
        try:
            assert self.log_path is not None
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self._lock, self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            return {"transport": "file", "ok": True}
        except OSError as exc:
            log.error("Wazuh file transport failed: %s", exc)
            return {"transport": "file", "ok": False, "error": str(exc)}

    def _to_syslog(self, line: str, severity: str) -> dict[str, Any]:
        pri = FACILITY_LOCAL4 * 8 + SYSLOG_SEVERITY.get(severity, 6)
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        message = f"<{pri}>1 {ts} {self.hostname} {SYSLOG_TAG} - - - {SYSLOG_TAG}: {line}"
        try:
            if self.protocol == "udp":
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.sendto(message.encode()[:65000], (self.syslog_host, self.syslog_port))
            else:
                with socket.create_connection((self.syslog_host, self.syslog_port), timeout=3) as s:
                    s.sendall((message + "\n").encode())
            return {"transport": f"syslog-{self.protocol}", "ok": True}
        except OSError as exc:
            log.error("Wazuh syslog transport failed: %s", exc)
            return {"transport": f"syslog-{self.protocol}", "ok": False, "error": str(exc)}
