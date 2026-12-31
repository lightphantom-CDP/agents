"""Capability-gated adapter for AWC Agent Studio administrative actions.

None of these AWC APIs are assumed to exist. A capability is used only when it is listed in
``AWC_VERIFIED_CAPABILITIES`` *and* an endpoint template is configured for it, e.g.::

    AWC_VERIFIED_CAPABILITIES=admin_session_cancel
    AWC_ENDPOINT_ADMIN_SESSION_CANCEL="POST /api/v2/sessions/{target}/cancel"

Otherwise the adapter returns ``manual_required`` with the runbook step the on-call engineer follows,
and the backend records that as a platform action for audit and SIEM visibility.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import httpx

RUNBOOKS = {
    "admin_session_cancel": "Agent Studio > Sessions: locate session {target}, stop the running workflow execution. "
                            "LII already denies every tool call for this session.",
    "session_revocation": "Agent Studio: invalidate session {target} and its conversation memory; confirm the session id cannot be resumed.",
    "mcp_containment_api": "Agent Studio > Tools: remove or disable tool '{target}' from the due-diligence workflow and re-deploy. "
                           "LII already blocks the tool at its gateway.",
    "deployment_switching": "Agent Studio > Workflows: deploy the last validated workflow version recorded in the recovery plan.",
}


@dataclass
class AdapterResult:
    capability: str
    target: str
    status: str  # executed | manual_required | failed
    detail: str
    runbook: str


class AwcAdapter:
    def __init__(self) -> None:
        self.base_url = os.getenv("AWC_BASE_URL", "").rstrip("/")
        self.token = os.getenv("AWC_API_TOKEN", "")
        self.verified = {c.strip() for c in os.getenv("AWC_VERIFIED_CAPABILITIES", "").split(",") if c.strip()}

    def execute(self, capability: str, target: str) -> AdapterResult:
        runbook = RUNBOOKS.get(capability, "").format(target=target)
        template = os.getenv(f"AWC_ENDPOINT_{capability.upper()}", "")
        if capability not in self.verified or not template or not self.base_url:
            return AdapterResult(capability, target, "manual_required",
                                 "capability not verified for this AWC environment", runbook)
        method, _, path = template.partition(" ")
        try:
            resp = httpx.request(method or "POST", f"{self.base_url}{path.format(target=target)}",
                                 headers={"Authorization": f"Bearer {self.token}"}, timeout=15)
            resp.raise_for_status()
            return AdapterResult(capability, target, "executed", f"HTTP {resp.status_code}", runbook)
        except httpx.HTTPError as exc:
            return AdapterResult(capability, target, "failed", str(exc)[:300], runbook)
