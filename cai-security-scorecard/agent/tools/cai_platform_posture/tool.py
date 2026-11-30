"""
Agent Studio tool — CAI workbench / project posture via CAI API v2 (cmlapi) and CDP CLI output.

Covers IAM-02, IAM-03, IAM-04, IAM-05, IAM-06, NET-01, NET-02 and writes an
asset inventory (projects, applications, models, jobs) for the other agents.

Read-only: the tool only calls list/get endpoints. Give it an API v2 key of a
dedicated read-only assessor user that is a Viewer on the target projects.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

OUTPUT_KEY = "tool_output"
TOOL_NAME = "cai_platform_posture"
ASSESSMENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,80}$")
CRN_RE = re.compile(r"^crn:cdp:ml:[a-z0-9-]+:[a-f0-9-]+:workspace:[a-f0-9-]+$")


class UserParameters(BaseModel):
    evidence_root: str = Field(default="security_assessments", description="Folder under /workflow_data for findings")
    cml_url: str = Field(default="", description="Workbench URL. Empty = CDSW_API_URL / CDSW_DOMAIN from the session")
    api_key: str = Field(default="", description="Leave empty; set CDSW_APIV2_KEY as a project environment variable")
    max_admins_per_project: int = Field(default=3)
    service_accounts: list[str] = Field(
        default=[],
        description="Usernames allowed to own deployed models/apps (machine users). Empty = IAM-06 not assessed",
    )
    workbench_crn: str = Field(default="", description="Workbench CRN for `cdp ml describe-workbench` (needs cdp CLI)")
    workbench_json_path: str = Field(
        default="",
        description="Alternative: path under /workflow_data to saved `cdp ml describe-workbench` JSON",
    )


class ToolParameters(BaseModel):
    assessment_id: str = Field(description="Assessment ID shared by all tools")
    project_name_filter: str = Field(
        default="",
        description="Only assess projects whose name contains this text (case-insensitive). Empty = all visible projects",
    )


def workflow_data_root() -> Path:
    return Path(os.environ.get("WORKFLOW_DATA_DIRECTORY", "/workflow_data"))


def assessment_dir(evidence_root: str, assessment_id: str) -> Path:
    root = Path(evidence_root)
    root = root if root.is_absolute() else workflow_data_root() / root
    return root / assessment_id


def write_findings(evidence_root: str, assessment_id: str, findings: list[dict[str, Any]], details: dict[str, Any]) -> Path:
    out = assessment_dir(evidence_root, assessment_id) / "findings" / f"{TOOL_NAME}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"tool": TOOL_NAME, "findings": findings, "details": details}, indent=2, default=str), encoding="utf-8")
    return out


def as_dict(obj: Any) -> dict[str, Any]:
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "to_dict"):
        return obj.to_dict()
    return {k: v for k, v in vars(obj).items() if not k.startswith("_")}


def paged(method: Any, key: str, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    token = None
    while True:
        params = dict(kwargs, page_size=100)
        if token:
            params["page_token"] = token
        resp = as_dict(method(*args, **params))
        items += [as_dict(i) for i in resp.get(key) or []]
        token = resp.get("next_page_token")
        if not token:
            return items


def cml_client(config: UserParameters) -> Any:
    import cmlapi

    url = config.cml_url or os.environ.get("CDSW_API_URL", "").replace("/api/v1", "")
    if not url and os.environ.get("CDSW_DOMAIN"):
        url = f"https://{os.environ['CDSW_DOMAIN']}"
    key = config.api_key or os.environ.get("CDSW_APIV2_KEY", "")
    if not url or not key:
        raise RuntimeError("Set CDSW_APIV2_KEY (and cml_url outside a CAI session)")
    return cmlapi.default_client(url=url, cml_api_key=key)


def username(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("username") or value.get("name") or "")
    return str(value or "")


def find_key(data: Any, names: set[str]) -> Any:
    if isinstance(data, dict):
        for k, v in data.items():
            if k in names:
                return v
            found = find_key(v, names)
            if found is not None:
                return found
    elif isinstance(data, list):
        for item in data:
            found = find_key(item, names)
            if found is not None:
                return found
    return None


def load_workbench(config: UserParameters) -> tuple[dict[str, Any] | None, str]:
    if config.workbench_json_path:
        path = workflow_data_root() / config.workbench_json_path
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8")), f"file {path}"
        return None, f"workbench_json_path not found: {path}"
    if config.workbench_crn:
        if not CRN_RE.match(config.workbench_crn):
            return None, "workbench_crn is not a valid ML workspace CRN"
        exe = shutil.which("cdp")
        if not exe:
            return None, "cdp CLI not installed in tool environment"
        for sub in ("describe-workbench", "describe-workspace"):
            proc = subprocess.run([exe, "ml", sub, "--workspace-crn", config.workbench_crn],
                                  capture_output=True, text=True, timeout=120)
            if proc.returncode == 0:
                return json.loads(proc.stdout), f"cdp ml {sub}"
        return None, (proc.stderr or "cdp ml describe failed")[-300:]
    return None, "No workbench_crn or workbench_json_path configured"


def network_findings(config: UserParameters) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    wb, source = load_workbench(config)
    if wb is None:
        return [
            {"check_id": "NET-01", "status": "not_assessed", "evidence": source},
            {"check_id": "NET-02", "status": "not_assessed", "evidence": source},
        ], {"workbench_source": source}

    public_lb = find_key(wb, {"usePublicLoadBalancer", "publicLoadBalancer", "enablePublicLoadBalancer"})
    allowlist = find_key(wb, {"loadBalancerIPWhitelists", "loadBalancerIpWhitelists", "subnetsForLoadBalancers_allowlist", "authorizedIPRanges"})
    private_cluster = find_key(wb, {"privateCluster", "enablePrivateCluster", "isPrivate"})
    findings = []
    if public_lb is None:
        findings.append({"check_id": "NET-01", "status": "not_assessed", "evidence": f"Load balancer setting not in {source} output"})
    elif not public_lb:
        findings.append({"check_id": "NET-01", "status": "pass", "evidence": "Private load balancer"})
    elif allowlist and "0.0.0.0/0" not in allowlist:
        findings.append({"check_id": "NET-01", "status": "pass", "evidence": f"Public load balancer restricted to {allowlist}"})
    else:
        findings.append({"check_id": "NET-01", "status": "fail", "evidence": f"Public load balancer open to the internet (allowlist={allowlist or 'none'})"})
    if private_cluster is None:
        findings.append({"check_id": "NET-02", "status": "not_assessed", "evidence": f"Private cluster setting not in {source} output"})
    else:
        findings.append({"check_id": "NET-02", "status": "pass" if private_cluster else "fail", "evidence": f"privateCluster={private_cluster}"})
    return findings, {"workbench_source": source, "public_lb": public_lb, "lb_allowlist": allowlist, "private_cluster": private_cluster}


def run_tool(config: UserParameters, args: ToolParameters) -> Any:
    if not ASSESSMENT_ID_RE.match(args.assessment_id):
        return {"error": f"Invalid assessment_id: {args.assessment_id!r}"}

    findings, net_details = network_findings(config)
    try:
        client = cml_client(config)
        projects = paged(client.list_projects, "projects")
    except Exception as exc:
        findings += [{"check_id": c, "status": "not_assessed", "evidence": f"CAI API unavailable: {str(exc)[:200]}"}
                     for c in ("IAM-02", "IAM-03", "IAM-04", "IAM-05", "IAM-06")]
        path = write_findings(config.evidence_root, args.assessment_id, findings, net_details)
        return {"tool": TOOL_NAME, "error": f"CAI API unavailable: {str(exc)[:200]}", "findings": findings, "evidence_file": str(path)}

    needle = args.project_name_filter.lower().strip()
    projects = [p for p in projects if needle in str(p.get("name", "")).lower()]
    inventory: list[dict[str, Any]] = []
    owners: list[tuple[str, str]] = []

    for project in projects:
        pid, pname = project.get("id"), project.get("name")
        apps = paged(client.list_applications, "applications", pid)
        models = paged(client.list_models, "models", pid)
        jobs = paged(client.list_jobs, "jobs", pid)
        try:
            collaborators = paged(client.list_project_collaborators, "collaborators", pid)
        except Exception:
            collaborators = []
        inventory.append({
            "project": pname,
            "project_id": pid,
            "visibility": project.get("visibility"),
            "owner": username(project.get("owner")),
            "applications": [{"name": a.get("name"), "subdomain": a.get("subdomain"), "status": a.get("status"),
                              "bypass_authentication": a.get("bypass_authentication")} for a in apps],
            "models": [{"name": m.get("name"), "id": m.get("id"), "auth_enabled": m.get("auth_enabled"),
                        "creator": username(m.get("creator"))} for m in models],
            "jobs": [{"name": j.get("name"), "schedule": j.get("schedule")} for j in jobs],
            "collaborators": [{"user": username(c.get("user") or c.get("username")), "permission": c.get("permission")} for c in collaborators],
        })
        visibility = str(project.get("visibility", "")).lower()
        findings.append({"check_id": "IAM-02", "asset": pname,
                         "status": "pass" if visibility == "private" else ("fail" if visibility == "public" else "partial"),
                         "evidence": f"{pname}: visibility={visibility or 'unknown'}"})
        admins = [c for c in inventory[-1]["collaborators"] if str(c["permission"]).lower() == "admin"]
        findings.append({"check_id": "IAM-03", "asset": pname,
                         "status": "pass" if len(admins) <= config.max_admins_per_project else "partial",
                         "evidence": f"{pname}: {len(admins)} admin collaborators of {len(collaborators)}"})
        for m in inventory[-1]["models"]:
            if m["auth_enabled"] is None:
                status, ev = "not_assessed", f"{pname}/{m['name']}: auth flag not returned"
            else:
                status, ev = ("pass" if m["auth_enabled"] else "fail"), f"{pname}/{m['name']}: auth_enabled={m['auth_enabled']}"
            findings.append({"check_id": "IAM-04", "asset": f"{pname}/{m['name']}", "status": status, "evidence": ev})
            owners.append((f"{pname}/model/{m['name']}", m["creator"]))
        for a in inventory[-1]["applications"]:
            bypass = bool(a["bypass_authentication"])
            findings.append({"check_id": "IAM-05", "asset": f"{pname}/{a['name']}", "status": "fail" if bypass else "pass",
                             "evidence": f"{pname}/{a['name']}: bypass_authentication={bypass}"})
        owners += [(f"{pname}/app/{a.get('name')}", username(a.get("creator"))) for a in apps]

    if not any(f["check_id"] == "IAM-04" for f in findings):
        findings.append({"check_id": "IAM-04", "status": "not_applicable", "evidence": "No model endpoints in scope"})
    if not any(f["check_id"] == "IAM-05" for f in findings):
        findings.append({"check_id": "IAM-05", "status": "not_applicable", "evidence": "No applications in scope"})
    if config.service_accounts and owners:
        personal = [f"{asset} by {user}" for asset, user in owners if user and user not in config.service_accounts]
        findings.append({"check_id": "IAM-06", "status": "partial" if personal else "pass",
                         "evidence": ("Deployed by personal accounts: " + ", ".join(personal[:6])) if personal else "All deployments owned by service accounts"})
    else:
        findings.append({"check_id": "IAM-06", "status": "not_assessed", "evidence": "service_accounts not configured or nothing deployed"})

    out_dir = assessment_dir(config.evidence_root, args.assessment_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "inventory.json").write_text(json.dumps(inventory, indent=2, default=str), encoding="utf-8")
    path = write_findings(config.evidence_root, args.assessment_id, findings, {**net_details, "projects_in_scope": len(projects)})

    failed = [f for f in findings if f["status"] == "fail"]
    return {
        "tool": TOOL_NAME,
        "projects_in_scope": [p["project"] for p in inventory],
        "asset_counts": {
            "applications": sum(len(p["applications"]) for p in inventory),
            "models": sum(len(p["models"]) for p in inventory),
            "jobs": sum(len(p["jobs"]) for p in inventory),
        },
        "failed_checks": [{k: f.get(k) for k in ("check_id", "asset", "evidence")} for f in failed[:20]],
        "checks_written": len(findings),
        "inventory_file": str(out_dir / "inventory.json"),
        "evidence_file": str(path),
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
