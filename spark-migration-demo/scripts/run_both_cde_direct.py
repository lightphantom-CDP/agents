#!/usr/bin/env python3
"""Deploy + run BOTH jobs directly on CDE (no agent, no repo sync).

  spark3-events-etl -> Spark 3 VC
  spark4-events-etl -> Spark 4 VC

Uses local file content from the repo and the same deploy_and_run_cde_job tool.

Usage:
  export CDE_JWT='<hadoop-jwt value from a logged-in CDE session>'
  # optional overrides:
  #   export CDE_SPARK3_JOBS_API_URL='https://c2l54mzt.cde-l5r2jpql.sha-ccf-cde.a97996.test.cldr.work/dex/api/v1'
  #   export CDE_SPARK4_JOBS_API_URL='https://hrk7m4cp.cde-l5r2jpql.sha-ccf-cde.a97996.test.cldr.work/dex/api/v1'
  python3 spark-migration-demo/scripts/run_both_cde_direct.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "spark-migration-demo"
TOOL_DIR = BASE / "agent-tools" / "deploy_and_run_cde_job"

sys.path.insert(0, str(TOOL_DIR))
from tool import ToolParameters, UserParameters, run_tool  # noqa: E402

DEFAULT_S3 = "https://c2l54mzt.cde-l5r2jpql.sha-ccf-cde.a97996.test.cldr.work/dex/api/v1"
DEFAULT_S4 = "https://hrk7m4cp.cde-l5r2jpql.sha-ccf-cde.a97996.test.cldr.work/dex/api/v1"

JOBS = [
    {
        "job_name": "spark3-events-etl",
        "spark_version": 3,
        "file": BASE / "jobs" / "spark3_events_etl" / "events_etl_spark3.py",
    },
    {
        "job_name": "spark4-events-etl",
        "spark_version": 4,
        "file": BASE / "jobs" / "spark4_events_etl" / "events_etl_spark4.py",
    },
]


def main() -> int:
    jwt = (os.getenv("CDE_JWT") or "").strip()
    if not jwt:
        print("ERROR: Set CDE_JWT (hadoop-jwt value from your CDE session).", file=sys.stderr)
        return 2

    s3 = (os.getenv("CDE_SPARK3_JOBS_API_URL") or DEFAULT_S3).strip()
    s4 = (os.getenv("CDE_SPARK4_JOBS_API_URL") or DEFAULT_S4).strip()

    cfg = UserParameters(
        spark3_jobs_api_url=s3,
        spark4_jobs_api_url=s4,
        tls_insecure="true",
        cde_run_enabled="true",
        cde_jwt=jwt,
    )

    overall_ok = True
    for spec in JOBS:
        name = spec["job_name"]
        print(f"\n{'='*60}\n==> {name}  (Spark {spec['spark_version']} VC)\n{'='*60}")
        content = spec["file"].read_text(encoding="utf-8")
        args = ToolParameters(
            job_name=name,
            file_name=spec["file"].name,
            file_content=content,
            spark_version=spec["spark_version"],
            user_confirmed=True,
            poll=True,
            safe_defaults=True,
        )
        out = run_tool(cfg, args)
        print(json.dumps(out, indent=2, default=str))
        # treat app_ok_run_failed (data correct, teardown issue) as non-fatal
        eff = out.get("effective_status")
        if not out.get("ran") or (eff not in ("succeeded", "finished", "app_ok_run_failed", None) and not out.get("app_succeeded")):
            overall_ok = False

    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
