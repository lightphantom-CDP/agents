#!/usr/bin/env python3
"""Deploy and run spark4-events-etl on CDE Spark 4 VC (no agent).

  export CDE_JWT='...'
  python3 spark-migration-demo/scripts/run_spark4_cde_direct.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL_DIR = ROOT / "spark-migration-demo" / "agent-tools" / "deploy_and_run_cde_job"
PY_FILE = ROOT / "spark-migration-demo" / "jobs" / "spark4_events_etl" / "events_etl_spark4.py"

sys.path.insert(0, str(TOOL_DIR))
from tool import ToolParameters, UserParameters, run_tool  # noqa: E402


def main() -> int:
    jwt = (os.getenv("CDE_JWT") or "").strip()
    if not jwt:
        print("ERROR: Set CDE_JWT (hadoop-jwt value from your CDE session).", file=sys.stderr)
        return 1

    base = (
        os.getenv("CDE_SPARK4_JOBS_API_URL")
        or "https://hrk7m4cp.cde-l5r2jpql.sha-ccf-cde.a97996.test.cldr.work/dex/api/v1"
    ).strip()

    content = PY_FILE.read_text(encoding="utf-8")
    cfg = UserParameters(
        spark4_jobs_api_url=base,
        tls_insecure="true",
        cde_run_enabled="true",
        cde_jwt=jwt,
    )
    args = ToolParameters(
        job_name="spark4-events-etl",
        file_name="events_etl_spark4.py",
        file_content=content,
        spark_version=4,
        user_confirmed=True,
        poll=True,
        safe_defaults=True,
    )
    out = run_tool(cfg, args)
    print(json.dumps(out, indent=2, default=str))
    return 0 if out.get("ran") else 1


if __name__ == "__main__":
    raise SystemExit(main())
