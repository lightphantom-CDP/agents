#!/usr/bin/env python3
"""
Replay claim reviews through the claim-review-ui pipeline so the agent monitor has history.

Each run goes through the same code path as clicking "Review" in claim-review-ui (guardrails,
retry, trace salvage, Evidence check) and is appended to the same evidence log. These are
real workflow runs, not simulated data.

Run in a CAI session in the same project as the apps (so /home/cdsw/agent-monitor is shared):

  export WORKFLOW_APP_URL="https://workflow-....cloudera.site"
  export CDSW_API_KEY="your-full-api-key"

  python scripts/replay_claims_for_monitor.py                      # 4 demo claims x 3 rounds
  python scripts/replay_claims_for_monitor.py --rounds 5 --workers 3
  python scripts/replay_claims_for_monitor.py --claims CLM-50021,CLM-50005

Drift demo: replay once against the clean policy index (agreement stays high), then point
the policy tool at the poisoned index and replay again — the monitor's agreement line drops
and AI_AGENT_AGREEMENT_DRIFT is emitted once it crosses the threshold.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from types import ModuleType

DEMO_CLAIMS = ("CLM-50021", "CLM-50005", "CLM-50003", "CLM-50001")


def _find_claim_ui() -> Path:
    candidates = []
    try:
        candidates.append(Path(__file__).resolve().parent.parent / "cai-applications" / "claim-review-ui")
    except NameError:
        pass
    override = os.getenv("CLAIM_REVIEW_UI_DIR", "").strip()
    if override:
        candidates.insert(0, Path(override).expanduser())
    project = os.getenv("CDSW_PROJECT", "").strip()
    if project:
        candidates.append(Path(f"/home/cdsw/{project}/claim-review-ui"))
        candidates.append(Path(f"/home/cdsw/{project}/cai-applications/claim-review-ui"))
    candidates.extend([Path.cwd() / "claim-review-ui", Path.cwd() / "cai-applications" / "claim-review-ui"])
    for path in candidates:
        if (path / "app.py").is_file():
            return path
    raise FileNotFoundError("claim-review-ui/app.py not found; set CLAIM_REVIEW_UI_DIR")


def load_claim_ui() -> ModuleType:
    app_py = _find_claim_ui() / "app.py"
    spec = importlib.util.spec_from_file_location("claim_review_ui_app", app_py)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def main() -> int:
    parser = argparse.ArgumentParser(description="Replay claim reviews into the agent monitor log")
    parser.add_argument("--claims", default=",".join(DEMO_CLAIMS), help="Comma-separated claim IDs")
    parser.add_argument("--rounds", type=int, default=3, help="Times to review each claim")
    parser.add_argument("--workers", type=int, default=2, help="Concurrent workflow runs")
    args = parser.parse_args()

    ui = load_claim_ui()
    cfg = ui.workflow_config()
    if not cfg["app_url"] or not cfg["api_key"]:
        print("ERROR: set WORKFLOW_APP_URL and CDSW_API_KEY")
        return 1

    claims = [c.strip().upper() for c in args.claims.split(",") if c.strip()]
    jobs = [c for _ in range(args.rounds) for c in claims]
    print(f"Workflow : {cfg['app_url']}")
    print(f"Log      : {ui.monitor_log_path()}")
    print(f"Runs     : {len(jobs)} ({len(claims)} claims x {args.rounds} rounds, {args.workers} workers)\n")

    def review(claim_id: str) -> tuple[str, dict, int, float]:
        started = time.monotonic()
        body, http_status = ui._run_workflow_chat({"message": f"Review claim {claim_id}"})
        return claim_id, body, http_status, time.monotonic() - started

    counts: dict[str, int] = {}
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = [pool.submit(review, claim_id) for claim_id in jobs]
        for done, future in enumerate(as_completed(futures), 1):
            claim_id, body, http_status, seconds = future.result()
            status = ui._run_status(body, http_status) or "not_logged"
            counts[status] = counts.get(status, 0) + 1
            ev = body.get("evidence") or {}
            print(
                f"[{done:>3}/{len(jobs)}] {claim_id}  {status:<18} "
                f"warehouse={ev.get('suggested_outcome') or '-':<17} agent={ev.get('recommendation') or '-':<17} "
                f"{seconds:5.0f}s  trace={body.get('trace_id') or '-'}"
            )

    graded = counts.get("verified", 0) + counts.get("mismatch", 0)
    print("\nSummary:", ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    if graded:
        print(f"Warehouse agreement this batch: {counts.get('verified', 0)}/{graded} = {counts.get('verified', 0) / graded:.0%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
