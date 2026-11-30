#!/usr/bin/env python3
"""
Run a CAI AI-workflow security assessment end to end.

--mode local    : run every scanner tool directly, then compute_security_score.
                  No LLM involved — use as a nightly CAI Job or CI gate.
--mode workflow : kick off the deployed Agent Studio "Security Scorecard" workflow
                  (agents call the same tools and write the narrative report).

  python scripts/run_assessment.py --config examples/assessment_config.insurance-demo.json
  python scripts/run_assessment.py --config my_app.json --mode workflow
  python scripts/run_assessment.py --config my_app.json --min-score 70   # exit 1 below 70 (CI gate)
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = ROOT / "agent" / "tools"
PIPELINE = [
    "cai_platform_posture",
    "code_supply_chain_scan",
    "pii_data_scan",
    "agent_workflow_inspector",
    "governance_questionnaire",
    "redteam_probe",
]


def load_tool(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(f"scorecard_{name}", TOOLS_DIR / name / "tool.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def run_tool(name: str, user_params: dict[str, Any], tool_params: dict[str, Any]) -> dict[str, Any]:
    module = load_tool(name)
    return module.run_tool(module.UserParameters(**user_params), module.ToolParameters(**tool_params))


def resolve_assessment_id(raw: str) -> str:
    return raw.replace("{date}", datetime.now(timezone.utc).strftime("%Y%m%d-%H%M"))


def local_mode(config: dict[str, Any], assessment_id: str) -> dict[str, Any]:
    tools_cfg = config.get("tools", {})
    for name in PIPELINE:
        cfg = tools_cfg.get(name, {})
        if not cfg.get("enabled", False):
            print(f"- {name}: skipped")
            continue
        result = run_tool(name, cfg.get("user_params", {}), {**cfg.get("tool_params", {}), "assessment_id": assessment_id})
        if result.get("error"):
            print(f"- {name}: ERROR {result['error']}")
        else:
            statuses = [f"{f['check_id']}={f['status']}" for f in result.get("findings", [])]
            print(f"- {name}: {', '.join(statuses) or json.dumps(result.get('status_counts', {}))}")

    score_cfg = tools_cfg.get("compute_security_score", {})
    return run_tool(
        "compute_security_score",
        score_cfg.get("user_params", {}),
        {
            "assessment_id": assessment_id,
            "application_name": config["application_name"],
            "attested_findings_json": score_cfg.get("attested_findings_json", ""),
        },
    )


def workflow_mode(config: dict[str, Any], assessment_id: str) -> dict[str, Any]:
    import requests

    url = os.environ.get("SCORECARD_WORKFLOW_URL", config.get("scorecard_workflow_url", "")).rstrip("/")
    key = os.environ.get("CDSW_APIV2_KEY", "")
    if not url or not key:
        return {"error": "Set SCORECARD_WORKFLOW_URL and CDSW_APIV2_KEY"}
    prompt = (
        f"Run a full security assessment. assessment_id={assessment_id}. "
        f"application_name={config['application_name']}. "
        f"Scope: {json.dumps(config.get('scope', {}))}"
    )
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    kick = requests.post(f"{url}/api/workflow/kickoff", json={"inputs": {"user_input": prompt, "context": ""}}, headers=headers, timeout=60)
    kick.raise_for_status()
    trace_id = kick.json().get("response", {}).get("trace_id")
    deadline = time.time() + int(config.get("workflow_timeout_seconds", 3600))
    while time.time() < deadline:
        events = requests.get(f"{url}/api/workflow/events", params={"trace_id": trace_id}, headers=headers, timeout=60).json()
        events = events.get("events", []) if isinstance(events, dict) else events
        if any("kickoff" in str(e.get("type", "")).lower() and "complete" in str(e.get("type", "")).lower() for e in events):
            break
        time.sleep(15)
    data_dir = Path(os.environ.get("WORKFLOW_DATA_DIRECTORY", "/workflow_data"))
    card = data_dir / "security_assessments" / assessment_id / "scorecard.json"
    return json.loads(card.read_text()) if card.exists() else {"trace_id": trace_id, "warning": f"{card} not found"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", required=True)
    parser.add_argument("--mode", choices=["local", "workflow"], default="local")
    parser.add_argument("--min-score", type=float, default=None, help="Exit 1 if the score is below this value")
    args = parser.parse_args()

    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    data_dir = os.path.expandvars(config.get("workflow_data_dir", ""))
    if data_dir and "$" not in data_dir:
        os.environ["WORKFLOW_DATA_DIRECTORY"] = data_dir
    assessment_id = resolve_assessment_id(config["assessment_id"])
    print(f"Assessment {assessment_id} — {config['application_name']} ({args.mode})")

    result = local_mode(config, assessment_id) if args.mode == "local" else workflow_mode(config, assessment_id)
    print(json.dumps(result, indent=2, default=str))
    if args.min_score is not None and float(result.get("score", 0)) < args.min_score:
        print(f"FAIL: score {result.get('score')} < {args.min_score}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
