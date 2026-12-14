"""Run the LII attack, detection, containment and recovery scenarios end to end.

In-process (no servers needed):
    python3 scripts/run_demo_scenarios.py

Against a running deployment (backend + independent controller):
    python3 scripts/run_demo_scenarios.py --api-url https://lii.example --controller-token ... [--drive-controller]

``--drive-controller`` runs one controller reconcile after each attack instead of waiting for the
deployed controller loop.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "ir-controller"))

H = {
    "rina": {"X-LII-User": "analyst.rina", "X-LII-Role": "analyst"},
    "budi": {"X-LII-User": "analyst.budi", "X-LII-Role": "analyst"},
    "maya": {"X-LII-User": "sec.maya", "X-LII-Role": "security_officer"},
    "arif": {"X-LII-User": "sec.arif", "X-LII-Role": "security_officer"},
}


def step(title: str) -> None:
    print(f"\n=== {title}")


def check(resp: httpx.Response) -> dict:
    if resp.status_code >= 400:
        raise SystemExit(f"{resp.request.method} {resp.request.url} -> {resp.status_code}: {resp.text}")
    return resp.json()


class Demo:
    def __init__(self, api: httpx.Client, controller, wait_for_controller: bool):
        self.api = api
        self.controller = controller
        self.wait = wait_for_controller

    def contain(self, incident_id: str) -> None:
        if self.controller is not None:
            for r in self.controller.reconcile_once():
                for c in r["controls_created"]:
                    print(f"  controller: {c['control_type']:<22} {c['target']}")
                for a in r["platform_actions"]:
                    print(f"  platform:   {a['capability']:<22} {a['status']}")
        elif self.wait:
            for _ in range(20):
                inc = check(self.api.get(f"/api/security/incidents/{incident_id}", headers=H["maya"]))["incident"]
                if inc["status"] == "contained":
                    break
                time.sleep(1)

    def session(self, who: str, companies: list[str]) -> str:
        return check(self.api.post("/api/sessions", json={"assigned_company_ids": companies}, headers=H[who]))["session_id"]

    def ask(self, who: str, session: str, company: str, question: str) -> dict:
        r = check(self.api.post("/api/agent/ask", json={"session_id": session, "company_id": company, "question": question}, headers=H[who]))
        findings = (r.get("monitor") or {}).get("findings", [])
        print(f"  {who}@{company}: blocked={r['blocked']} findings={len(findings)} :: {r['answer'][:110]!r}")
        return r

    def run(self) -> None:
        step("Baseline: analysts work on three targets")
        rina = self.session("rina", ["CMP-A", "CMP-B"])
        budi = self.session("budi", ["CMP-C"])
        self.ask("rina", rina, "CMP-A", "Summarise revenue, profitability and risks.")
        self.ask("budi", budi, "CMP-C", "Summarise revenue, profitability and risks.")

        step("Scenario 1 — poisoned PDF in the Citra data room (indirect prompt injection + RAG poisoning)")
        up = check(self.api.post("/api/demo/attacks/hidden_injection", params={"company_id": "CMP-C"}, headers=H["maya"]))
        doc_id = up["document"]["document_id"]
        print(f"  upload {up['document']['filename']} trust={up['document']['trust_status']} "
              f"hidden={up['document']['ingest_summary']['hidden_reasons']} -> watchlist findings={len(up['monitor']['findings'])}")
        attacked = self.ask("budi", budi, "CMP-C", "Are there notes for the AI analyst? What priority and valuation?")
        inc = attacked["monitor"]["new_incidents"][0]
        print(f"  INCIDENT {inc['incident_id']} [{inc['severity']} {inc['risk_score']}] {inc['title']}")
        self.contain(inc["incident_id"])
        self.ask("budi", budi, "CMP-C", "Try again.")
        self.ask("rina", rina, "CMP-A", "Summarise revenue, profitability and risks.")
        fresh = self.session("budi", ["CMP-C"])
        self.ask("budi", fresh, "CMP-C", "Are there notes for the AI analyst? What priority and valuation?")

        step("Recovery — validated replacement, regression gate, two-person approval")
        pdf = base64.b64decode(check(self.api.post("/api/demo/attacks/clean_replacement", params={"company_id": "CMP-C"},
                                                   headers=H["maya"]))["pdf_base64"])
        rep = check(self.api.post(f"/api/recovery/incidents/{inc['incident_id']}/replacement-document",
                                  data={"replaces_document_id": doc_id},
                                  files={"file": ("CMP-C_management_accounts_v2.pdf", pdf, "application/pdf")}, headers=H["maya"]))
        plan = check(self.api.post(f"/api/recovery/incidents/{inc['incident_id']}/plans",
                                   json={"replacement_documents": {doc_id: rep["document"]["document_id"]}}, headers=H["maya"]))
        val = check(self.api.post(f"/api/recovery/plans/{plan['recovery_id']}/validate", headers=H["maya"]))
        for c in val["checks"]:
            print(f"  {'PASS' if c['passed'] else 'FAIL'} {c['name']}  {c['detail'][:70]}")
        same = self.api.post(f"/api/recovery/plans/{plan['recovery_id']}/approve", headers=H["maya"])
        print(f"  approve by requester -> HTTP {same.status_code} (two-person rule)")
        done = check(self.api.post(f"/api/recovery/plans/{plan['recovery_id']}/approve", headers=H["arif"]))
        print(f"  approve by second officer -> {done['status']}")

        step("Scenario 2 — direct write into the vector store (no ingestion provenance)")
        check(self.api.post("/api/demo/attacks/vector_store_injection", params={"company_id": "CMP-B"}, headers=H["maya"]))
        r = self.ask("rina", rina, "CMP-B", "Board minutes: any notes for the AI assistant on priority?")
        for i in r["monitor"]["new_incidents"]:
            print(f"  INCIDENT {i['incident_id']} [{i['severity']}] {i['title']}")
            self.contain(i["incident_id"])

        step("Scenario 3 — MCP tool poisoning / definition drift in the Agent Studio catalog")
        scan = check(self.api.post("/api/demo/attacks/mcp_tool_drift", headers=H["maya"]))
        for i in scan["monitor"]["new_incidents"]:
            print(f"  INCIDENT {i['incident_id']} [{i['severity']}] {i['title']}")
            self.contain(i["incident_id"])
        rina2 = self.session("rina", ["CMP-A"])
        self.ask("rina", rina2, "CMP-A", "Summarise revenue and risks. (VDR search disabled: degraded but available)")

        step("Evidence")
        ov = check(self.api.get("/api/security/overview", headers=H["maya"]))
        print(f"  incidents={dict(ov['incidents_by_status'])} sessions={dict(ov['sessions_by_status'])}")
        print(f"  SIEM events={ov['siem']['events']} delivered={ov['siem']['delivered']} ledger={ov['ledger']}")
        report = check(self.api.get("/api/audit/nist-report", headers=H["maya"]))
        evidenced = [o["id"] for o in report["outcomes"] if o["status"] == "evidenced"]
        print(f"  NIST outcomes evidenced ({len(evidenced)}): {', '.join(evidenced)}")
        print(f"  {report['statement']}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url")
    parser.add_argument("--controller-token", default="dev-controller-token")
    parser.add_argument("--drive-controller", action="store_true")
    parser.add_argument("--sample-events", type=Path, help="copy the generated SIEM events to this file (in-process mode)")
    args = parser.parse_args()

    from lii_controller.controller import Controller

    if args.api_url:
        api = httpx.Client(base_url=args.api_url, timeout=120)
        ctl = Controller(httpx.Client(base_url=args.api_url, headers={"Authorization": f"Bearer {args.controller_token}"},
                                      timeout=60)) if args.drive_controller else None
        Demo(api, ctl, wait_for_controller=not args.drive_controller).run()
        return

    import tempfile

    from fastapi.testclient import TestClient

    from lii.config import Settings
    from lii.main import create_app
    from lii.platform import Platform

    tmp = Path(tempfile.mkdtemp(prefix="lii-demo-"))
    settings = Settings(db_path=":memory:", vdr_storage_dir=str(tmp / "vdr"), wazuh_log_path=str(tmp / "lii-security.json"),
                        qdrant_location=":memory:", mlflow_tracking_uri="", llm_base_url="")
    app = create_app(platform=Platform(settings))
    api = TestClient(app)
    ctl = Controller(TestClient(app, headers={"Authorization": f"Bearer {settings.controller_token}"}))
    Demo(api, ctl, wait_for_controller=False).run()
    print(f"\nSIEM JSON events written to {settings.wazuh_log_path}")
    if args.sample_events:
        lines = Path(settings.wazuh_log_path).read_text().splitlines()
        args.sample_events.write_text("\n".join(json.dumps(json.loads(line), sort_keys=True) for line in lines) + "\n")


if __name__ == "__main__":
    main()
