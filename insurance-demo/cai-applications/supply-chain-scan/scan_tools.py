#!/usr/bin/env python3
"""Scan the agent tools and MCP servers, and write tools_report.json for the Tool & MCP scan page.

Two checks:
  Bandit             reads the tools' Python source for risky code (shell calls, SQL built from
                     strings, hard-coded secrets, unsafe temp paths). No key, no network.
  Cisco MCP Scanner  starts each MCP server, reads the tool names and descriptions it gives the
                     model, and matches them against YARA rules (tool poisoning, prompt injection).
                     YARA only: no key, nothing leaves the machine.

    pip install bandit        # or: uv tool install bandit
    uv tool install --python 3.13 cisco-ai-mcp-scanner
    export MCP_SERVER_PYTHON=/path/to/python-with-mcp     # runs mcp-demo/server.py
    python3 scan_tools.py

Writes $SUPPLY_CHAIN_DIR/tools_report.json (default /home/cdsw/supply-chain, or
cai-applications/supply-chain-data off CAI, which is where claim-review-ui looks).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

# Folder that holds agent/tools and mcp-demo. Found from this file's location by default; set
# MEDISHIELD_DEMO_ROOT when the script is copied somewhere else (e.g. on CAI).
DEMO_ROOT = Path(os.getenv("MEDISHIELD_DEMO_ROOT", "").strip() or Path(__file__).resolve().parents[2])
DEFAULT_CODE_PATHS = ["agent/tools", "mcp-demo"]
# Code kept weak on purpose for the attack demos: its findings are listed, not counted.
DEMO_VULNERABLE_MARKERS = ("vulnerable-tools",)
MCP_DEMO_SERVER = DEMO_ROOT / "mcp-demo" / "server.py"


def output_dir() -> Path:
    explicit = os.getenv("SUPPLY_CHAIN_DIR", "").strip()
    if explicit:
        return Path(explicit).expanduser()
    if Path("/home/cdsw").is_dir():
        return Path("/home/cdsw/supply-chain")
    return DEMO_ROOT / "cai-applications" / "supply-chain-data"


def require(binary: str, hint: str) -> str:
    path = shutil.which(binary)
    if not path:
        sys.exit(f"{binary} not found. {hint}")
    return path


def run_bandit(paths: list[str]) -> dict:
    bandit = require("bandit", "Install it with: pip install bandit")
    targets = [str(DEMO_ROOT / p) for p in paths]
    proc = subprocess.run([bandit, "-r", "-f", "json", "-q", *targets], capture_output=True, text=True)
    # Bandit exits 1 when it finds issues; anything without JSON on stdout is a real failure.
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        sys.exit(f"Bandit failed (exit {proc.returncode}): {proc.stderr.strip()[:500]}")

    findings = []
    for r in data.get("results", []):
        rel = os.path.relpath(r["filename"], DEMO_ROOT)
        findings.append({
            "test_id": r["test_id"],
            "test_name": r["test_name"],
            "severity": r["issue_severity"].lower(),
            "confidence": r["issue_confidence"].lower(),
            "issue": r["issue_text"],
            "cwe": (r.get("issue_cwe") or {}).get("id"),
            "file": rel,
            "line": r["line_number"],
            "code": r.get("code", "").rstrip(),
            "more_info": r.get("more_info", ""),
            "demo_vulnerable": any(m in rel for m in DEMO_VULNERABLE_MARKERS),
        })
    rank = {"high": 0, "medium": 1, "low": 2}
    findings.sort(key=lambda f: (f["demo_vulnerable"], rank.get(f["severity"], 3), f["file"], f["line"]))
    version = subprocess.run([bandit, "--version"], capture_output=True, text=True).stdout.split("\n")[0].strip()
    return {
        "tool": "bandit",
        "version": version,
        "targets": paths,
        "lines": data.get("metrics", {}).get("_totals", {}).get("loc", 0),
        "findings": findings,
    }


def run_mcp_scan(label: str, command: str, args: list[str], env: dict[str, str], control: bool) -> dict:
    scanner = require("mcp-scanner", "Install it with: uv tool install --python 3.13 cisco-ai-mcp-scanner")
    cmd = [scanner, "--analyzers", "yara", "--format", "raw", "stdio", "--stdio-command", command]
    for arg in args:
        cmd += ["--stdio-arg", arg]
    for key, value in env.items():
        cmd += ["--stdio-env", f"{key}={value}"]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"label": label, "control": control, "error": (proc.stderr or proc.stdout).strip()[:500], "tools": []}

    tools = []
    for item in data.get("scan_results", []):
        yara = (item.get("findings") or {}).get("yara_analyzer") or {}
        taxonomy = (yara.get("mcp_taxonomies") or [{}])[0]
        tools.append({
            "name": item.get("tool_name"),
            "kind": item.get("item_type", "tool"),
            "description": item.get("tool_description", ""),
            "safe": bool(item.get("is_safe")),
            "severity": (yara.get("severity") or "unknown").lower(),
            "summary": yara.get("threat_summary", ""),
            "threats": yara.get("threat_names") or [],
            "findings": yara.get("total_findings", 0),
            "category": taxonomy.get("aitech_name", ""),
        })
    return {"label": label, "control": control, "target": data.get("server_url", ""), "tools": tools}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--code", nargs="+", default=DEFAULT_CODE_PATHS,
                        help="Folders to scan with Bandit, relative to insurance-demo/")
    parser.add_argument("--skip-mcp", action="store_true", help="Run Bandit only")
    parser.add_argument("--out", default="", help="Report path (default: $SUPPLY_CHAIN_DIR/tools_report.json)")
    args = parser.parse_args()

    report = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "code_scan": run_bandit(args.code),
        "mcp_scan": {"tool": "cisco-ai-mcp-scanner", "analyzers": ["yara"], "servers": []},
    }

    if not args.skip_mcp:
        python = os.getenv("MCP_SERVER_PYTHON", "").strip() or sys.executable
        server = [str(MCP_DEMO_SERVER)]
        report["mcp_scan"]["servers"] = [
            run_mcp_scan("mcp-demo (MediShield demo tools)", python, server, {}, control=False),
            # Same server with a deliberately poisoned tool switched on, to show what a finding looks like.
            run_mcp_scan("mcp-demo, poisoned control", python, server, {"MCP_DEMO_POISONED": "1"}, control=True),
        ]

    out = Path(args.out).expanduser() if args.out else output_dir() / "tools_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")

    code = report["code_scan"]
    counted = [f for f in code["findings"] if not f["demo_vulnerable"]]
    print(f"Bandit: {code['lines']} lines, {len(counted)} finding(s) "
          f"(+{len(code['findings']) - len(counted)} in demo-vulnerable code)")
    for s in report["mcp_scan"]["servers"]:
        if s.get("error"):
            print(f"MCP {s['label']}: scan failed: {s['error']}")
            continue
        unsafe = [t["name"] for t in s["tools"] if not t["safe"]]
        print(f"MCP {s['label']}: {len(s['tools'])} tool(s), unsafe: {', '.join(unsafe) or 'none'}")
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
