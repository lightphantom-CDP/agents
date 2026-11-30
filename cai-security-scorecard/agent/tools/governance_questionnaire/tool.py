"""
Agent Studio tool — turn the customer's governance questionnaire into scored findings.

Some controls cannot be observed by a scanner (SSO/MFA, Ranger policy design,
SIEM forwarding, incident response). The customer answers them in a JSON
questionnaire stored in workflow data. Rules:
  * "yes" + evidence reference  -> pass
  * "yes" without evidence      -> partial (unverified claim)
  * "partial"                   -> partial
  * "no"                        -> fail
  * "na" + justification        -> not_applicable, otherwise not_assessed
If the questionnaire file does not exist, a blank template is written there.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

OUTPUT_KEY = "tool_output"
TOOL_NAME = "governance_questionnaire"
ASSESSMENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,80}$")

QUESTIONS = {
    "IAM-01": "Do users sign in to the CAI workbench only through CDP SSO with your IdP, with MFA enforced and no shared accounts?",
    "IAM-07": "Are API keys used by applications, jobs and workflows scoped, given an expiry and rotated at least every 90 days?",
    "IAM-08": "Do tools access data with the user's/service workload identity governed by Ranger (IDBroker/RAZ), with no shared DB passwords?",
    "NET-04": "Is outbound network traffic from CAI runtimes restricted to approved destinations (proxy or firewall allowlist)?",
    "SEC-05": "Does each workflow use its own LLM provider key with spend limits or budget alerts?",
    "SCM-04": "Are the ML Runtime / container images used by the workflow scanned for CVEs, with no open critical findings?",
    "SCM-06": "Is an SBOM (CycloneDX/SPDX) produced for the workflow, tools and runtime on every release?",
    "DAT-03": "Do Ranger policies give the workflow's tools read-only, least-privilege access to only the tables/columns they need?",
    "DAT-04": "Is data at rest (cloud storage, vector DB, workflow data) encrypted, preferably with customer-managed keys?",
    "DAT-07": "Is a retention period defined and enforced for prompts, traces and outputs?",
    "OPS-01": "Are workflow traces and CAI audit events retained and forwarded to your SIEM?",
    "OPS-02": "Do you alert on guardrail block rate, error rate and token spend for this workflow?",
    "OPS-03": "Do workflow changes go through change control (separate dev/prod, approval, evaluation pass before deploy)?",
    "OPS-04": "Is the use case registered with a named risk owner, risk tier and model/system card?",
    "OPS-05": "Is there an AI incident playbook including a kill switch (stop model/app, rotate keys, notify DPO)?",
    "OPS-06": "Is workbench backup enabled and has a restore been tested?",
}


class UserParameters(BaseModel):
    evidence_root: str = Field(default="security_assessments", description="Folder under /workflow_data for findings")


class ToolParameters(BaseModel):
    assessment_id: str = Field(description="Assessment ID shared by all tools")
    questionnaire_path: str = Field(
        description="Questionnaire JSON path relative to /workflow_data, e.g. questionnaires/claims-app.json",
    )


def workflow_data_root() -> Path:
    return Path(os.environ.get("WORKFLOW_DATA_DIRECTORY", "/workflow_data"))


def write_findings(evidence_root: str, assessment_id: str, findings: list[dict[str, Any]], details: dict[str, Any]) -> Path:
    root = Path(evidence_root)
    root = root if root.is_absolute() else workflow_data_root() / root
    out = root / assessment_id / "findings" / f"{TOOL_NAME}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"tool": TOOL_NAME, "findings": findings, "details": details}, indent=2), encoding="utf-8")
    return out


def template() -> dict[str, Any]:
    return {
        "respondent": "",
        "role": "",
        "date": "",
        "answers": [
            {"check_id": cid, "question": q, "answer": "", "evidence": "", "justification": ""}
            for cid, q in QUESTIONS.items()
        ],
    }


def to_finding(answer: dict[str, Any]) -> dict[str, Any]:
    cid = str(answer.get("check_id", "")).upper()
    value = str(answer.get("answer", "")).strip().lower()
    evidence = str(answer.get("evidence", "")).strip()
    justification = str(answer.get("justification", "")).strip()
    if value == "yes":
        status = "pass" if evidence else "partial"
        note = f"Attested yes; evidence: {evidence}" if evidence else "Attested yes without evidence (unverified)"
    elif value == "partial":
        status, note = "partial", f"Partially implemented. {evidence or justification}".strip()
    elif value == "no":
        status, note = "fail", f"Not implemented. {justification}".strip()
    elif value in ("na", "n/a"):
        status = "not_applicable" if justification else "not_assessed"
        note = f"Not applicable: {justification}" if justification else "Marked N/A without justification"
    else:
        status, note = "not_assessed", "No answer"
    return {"check_id": cid, "status": status, "evidence": note[:500], "source": TOOL_NAME}


def run_tool(config: UserParameters, args: ToolParameters) -> Any:
    if not ASSESSMENT_ID_RE.match(args.assessment_id):
        return {"error": f"Invalid assessment_id: {args.assessment_id!r}"}
    base = workflow_data_root().resolve()
    path = (base / args.questionnaire_path).resolve()
    if base not in path.parents:
        return {"error": "questionnaire_path must be inside /workflow_data"}

    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(template(), indent=2), encoding="utf-8")
        findings = [{"check_id": cid, "status": "not_assessed", "evidence": "Questionnaire not answered yet"} for cid in QUESTIONS]
        write_findings(config.evidence_root, args.assessment_id, findings, {"questionnaire": str(path), "template_created": True})
        return {"tool": TOOL_NAME, "template_created": str(path), "questions": len(QUESTIONS),
                "agent_instruction": "Ask the customer to fill this questionnaire, then run the assessment again."}

    data = json.loads(path.read_text(encoding="utf-8"))
    answers = {str(a.get("check_id", "")).upper(): a for a in data.get("answers", [])}
    findings = [to_finding(answers.get(cid, {"check_id": cid})) for cid in QUESTIONS]
    out = write_findings(config.evidence_root, args.assessment_id, findings,
                         {"questionnaire": str(path), "respondent": data.get("respondent"), "date": data.get("date")})
    counts: dict[str, int] = {}
    for f in findings:
        counts[f["status"]] = counts.get(f["status"], 0) + 1
    return {
        "tool": TOOL_NAME,
        "respondent": data.get("respondent"),
        "status_counts": counts,
        "gaps": [{"check_id": f["check_id"], "status": f["status"], "evidence": f["evidence"]}
                 for f in findings if f["status"] in ("fail", "partial", "not_assessed")],
        "evidence_file": str(out),
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--user-params", required=True)
    parser.add_argument("--tool-params", required=True)
    cli_args = parser.parse_args()

    user_config = UserParameters(**json.loads(cli_args.user_params))
    tool_args = ToolParameters(**json.loads(cli_args.tool_params))
    result = run_tool(user_config, tool_args)
    print(OUTPUT_KEY, json.dumps(result, indent=2, default=str))
