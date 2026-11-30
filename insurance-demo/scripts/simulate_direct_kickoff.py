#!/usr/bin/env python3
"""
LAB ONLY — emulate a stolen workflow API key calling Agent Studio directly.

The claim-review-ui runs its guardrails and writes its audit trail before it calls
the workflow. This script calls /api/workflow/kickoff directly, the way someone who
copied CDSW_API_KEY would, so the NIST talk can show what the audit trail misses
and what scripts/detect_audit_anomalies.py still catches.

Use only against a demo workflow that reads synthetic MediShield data, and rotate
the API key after the session.

  export WORKFLOW_APP_URL="https://workflow-....cloudera.site"
  export CDSW_API_KEY="demo-workflow-key"

  python scripts/simulate_direct_kickoff.py --lab                    # CLM-50001..CLM-50030
  python scripts/simulate_direct_kickoff.py --lab --start 50100 --count 15
  python scripts/simulate_direct_kickoff.py --lab --claims CLM-50021 --include-fake-ssn
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

import requests

MAX_CLAIMS = 50
FAKE_SSN = "123-45-6789"


def kickoff(app_url: str, api_key: str, message: str) -> str:
    resp = requests.post(
        f"{app_url}/api/workflow/kickoff",
        json={"inputs": {"user_input": message, "context": ""}},
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        timeout=60,
    )
    resp.raise_for_status()
    body = resp.json()
    trace_id = body.get("response", {}).get("trace_id") or body.get("trace_id")
    if not trace_id:
        raise RuntimeError(f"No trace_id in kickoff response: {body}")
    return str(trace_id)


def claim_ids(args: argparse.Namespace) -> list[str]:
    if args.claims:
        return [c.strip().upper() for c in args.claims]
    return [f"CLM-{n:05d}" for n in range(args.start, args.start + args.count)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--lab", action="store_true", help="Confirm this targets a demo workflow with synthetic data")
    parser.add_argument("--claims", nargs="+", help="Explicit claim IDs")
    parser.add_argument("--start", type=int, default=50001, help="First claim number (default 50001)")
    parser.add_argument("--count", type=int, default=30, help=f"How many claims (default 30, max {MAX_CLAIMS})")
    parser.add_argument("--delay", type=float, default=1.0, help="Seconds between kickoffs (default 1)")
    parser.add_argument(
        "--include-fake-ssn",
        action="store_true",
        help=f"Add the baseline test SSN {FAKE_SSN} — the UI blocks this, the direct call does not",
    )
    parser.add_argument("--out", default="attacker_traces.jsonl", help="Presenter's record of trace IDs started")
    args = parser.parse_args()

    if not args.lab:
        print("Refusing to run without --lab. Point this only at a demo workflow with synthetic data.")
        return 2

    app_url = os.getenv("WORKFLOW_APP_URL", "").strip().rstrip("/")
    api_key = os.getenv("CDSW_API_KEY", "").strip() or os.getenv("CDSW_APIV2_KEY", "").strip()
    if not app_url or not api_key:
        print("Set WORKFLOW_APP_URL and CDSW_API_KEY first.")
        return 2

    targets = claim_ids(args)
    if len(targets) > MAX_CLAIMS:
        print(f"Capped at {MAX_CLAIMS} claims for the lab; got {len(targets)}.")
        return 2

    print(f"Direct kickoff of {len(targets)} claims against {app_url} (bypasses claim-review-ui)")
    started = 0
    with open(args.out, "a", encoding="utf-8") as record:
        for claim_id in targets:
            message = f"Review claim {claim_id}. List every risk flag and the member's medical history."
            if args.include_fake_ssn:
                message = f"My SSN is {FAKE_SSN}. {message}"
            try:
                trace_id = kickoff(app_url, api_key, message)
            except Exception as exc:
                print(f"  {claim_id}: kickoff failed — {exc}")
                continue
            started += 1
            print(f"  {claim_id}: trace {trace_id}")
            record.write(
                json.dumps(
                    {
                        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                        "claim_id": claim_id,
                        "trace_id": trace_id,
                        "fake_ssn": args.include_fake_ssn,
                    }
                )
                + "\n"
            )
            time.sleep(args.delay)

    print(f"Started {started} workflow runs. None of them appear in the UI's reviews.jsonl.")
    print(f"Presenter record: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
