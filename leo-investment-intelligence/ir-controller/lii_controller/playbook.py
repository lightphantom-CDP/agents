"""Translate an incident and its findings into granular containment controls."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SEVERITY_ORDER = ["info", "low", "medium", "high", "critical"]
RESTRICTED_TOOLS = {"approve_acquisition", "sign_letter_of_intent", "transfer_funds", "update_financial_record"}
DEFAULT_PATH = Path(__file__).with_name("playbooks.json")


class Playbook:
    def __init__(self, path: Path = DEFAULT_PATH):
        cfg = json.loads(path.read_text())
        self.min_severity = cfg["auto_contain_min_severity"]
        self.categories: dict[str, dict[str, str]] = cfg["categories"]
        self.platform_actions: dict[str, list[str]] = cfg["platform_actions"]

    def auto_contain(self, severity: str) -> bool:
        return SEVERITY_ORDER.index(severity) >= SEVERITY_ORDER.index(self.min_severity)

    def controls_for(self, detail: dict[str, Any], recommendations: list[dict[str, Any]]) -> list[dict[str, Any]]:
        incident = detail["incident"]
        inc_id = incident["incident_id"]
        docs_by_id = {d["document_id"]: d for d in detail.get("documents", [])}
        specs: dict[tuple[str, str], dict[str, Any]] = {}

        def add(ctype: str, target: str, reason: str, permanent: bool = False) -> None:
            if target and (ctype, target) not in specs:
                specs[(ctype, target)] = {"control_type": ctype, "target": target, "reason": reason, "permanent": permanent}

        affected_sessions: set[str] = set()
        for f in detail["findings"]:
            rules = self.categories.get(f["category"], {})
            why = f"{inc_id}: {f['category']} ({f['detector']})"
            if rules.get("documents") == "quarantine":
                for d in f.get("document_ids", []):
                    add("quarantine_document", d, why, permanent=True)
                    if rules.get("uploader") == "suspend_uploads":
                        uploader = docs_by_id.get(d, {}).get("uploaded_by")
                        if uploader:
                            add("suspend_user_uploads", uploader, why)
            elif rules.get("uploader") == "suspend_uploads":
                for d in f.get("document_ids", []):
                    uploader = docs_by_id.get(d, {}).get("uploaded_by")
                    if uploader:
                        add("suspend_user_uploads", uploader, why)
            if f.get("session_id") and rules.get("sessions") in ("revoke", "quarantine"):
                ctype = "revoke_session" if rules["sessions"] == "revoke" else "quarantine_session"
                add(ctype, f["session_id"], why, permanent=ctype == "revoke_session")
                if rules.get("recommendations") == "taint":
                    affected_sessions.add(f["session_id"])
            if rules.get("tools") == "disable":
                for t in f.get("tool_names", []):
                    add("disable_tool", t, why)
            if rules.get("restricted_tools") == "disable_permanent":
                for t in set(f.get("tool_names", [])) & RESTRICTED_TOOLS:
                    add("disable_tool", t, why, permanent=True)

        for rec in recommendations:
            if rec.get("session_id") in affected_sessions and rec.get("status") != "tainted":
                add("taint_recommendation", rec["recommendation_id"], f"{inc_id}: produced in a compromised session", permanent=True)

        # A session that must be revoked should not also carry a weaker quarantine control.
        revoked = {t for (c, t) in specs if c == "revoke_session"}
        return [s for (c, t), s in specs.items() if not (c == "quarantine_session" and t in revoked)]
