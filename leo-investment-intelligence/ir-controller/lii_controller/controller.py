"""Reconciliation loop.

The controller is deliberately separate from the monitored application: it has its own deployment,
service account and token, and only uses the public LII API. If the application is compromised, the
controller's decision logic is not.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any

import httpx

from .awc_adapter import AwcAdapter
from .playbook import Playbook

log = logging.getLogger("lii-controller")


class Controller:
    def __init__(self, client: httpx.Client, playbook: Playbook | None = None, adapter: AwcAdapter | None = None):
        self.client = client
        self.playbook = playbook or Playbook()
        self.adapter = adapter or AwcAdapter()

    def reconcile_once(self) -> list[dict[str, Any]]:
        """Contain every open/contained incident to its playbook state. Returns a report per incident acted on."""
        incidents = self._get("/api/security/incidents", params={"status": "open,contained"})
        reports = []
        for inc in incidents:
            if not self.playbook.auto_contain(inc["severity"]):
                log.info("Incident %s (%s) below auto-containment severity; left for analyst triage", inc["incident_id"], inc["severity"])
                continue
            detail = self._get(f"/api/security/incidents/{inc['incident_id']}")
            recs = self._get("/api/recommendations")
            specs = self.playbook.controls_for(detail, recs)
            if not specs:
                continue
            created = self._post(f"/api/response/incidents/{inc['incident_id']}/containment", {"controls": specs})["created"]
            actions = []
            for control in created:
                for capability in self.playbook.platform_actions.get(control["control_type"], []):
                    result = self.adapter.execute(capability, control["target"])
                    self._post(f"/api/response/incidents/{inc['incident_id']}/platform-actions", {
                        "capability": result.capability, "target": result.target, "status": result.status,
                        "detail": result.detail, "runbook": result.runbook,
                    })
                    actions.append(result.__dict__)
            if created:
                log.warning("Contained %s with %d control(s)", inc["incident_id"], len(created))
                reports.append({"incident_id": inc["incident_id"], "controls_created": created, "platform_actions": actions})
        return reports

    def run_forever(self, interval: float) -> None:
        while True:
            try:
                self.reconcile_once()
            except httpx.HTTPError as exc:
                log.error("Reconcile failed: %s", exc)
            time.sleep(interval)

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        resp = self.client.get(path, params=params)
        resp.raise_for_status()
        return resp.json()

    def _post(self, path: str, body: dict[str, Any]) -> Any:
        resp = self.client.post(path, json=body)
        resp.raise_for_status()
        return resp.json()


def build_client() -> httpx.Client:
    return httpx.Client(
        base_url=os.getenv("LII_API_URL", "http://localhost:8000"),
        headers={"Authorization": f"Bearer {os.getenv('LII_CONTROLLER_TOKEN', 'dev-controller-token')}"},
        timeout=30,
    )
