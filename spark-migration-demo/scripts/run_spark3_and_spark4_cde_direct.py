#!/usr/bin/env python3
"""Deploy and run spark3-events-etl + spark4-events-etl on CDE (no repo sync).

  export CDE_JWT='...'   # hadoop-jwt cookie value from logged-in CDE session
  python3 spark-migration-demo/scripts/run_spark3_and_spark4_cde_direct.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL_DIR = ROOT / "spark-migration-demo" / "agent-tools" / "deploy_and_run_cde_job"

SPARK3_PY = ROOT / "spark-migration-demo" / "jobs" / "spark3_events_etl" / "events_etl_spark3.py"
SPARK4_PY = ROOT / "spark-migration-demo" / "jobs" / "spark4_events_etl" / "events_etl_spark4.py"

sys.path.insert(0, str(TOOL_DIR))
from tool import ToolParameters, UserParameters, run_tool  # noqa: E402

SPARK3_URL = (
    os.getenv("CDE_SPARK3_JOBS_API_URL")
    or "https://c2l54mzt.cde-l5r2jpql.sha-ccf-cde.a97996.test.cldr.work/dex/api/v1"
).strip()
SPARK4_URL = (
    os.getenv("CDE_SPARK4_JOBS_API_URL")
    or "https://hrk7m4cp.cde-l5r2jpql.sha-ccf-cde.a97996.test.cldr.work/dex/api/v1"
).strip()


def _run_one(
    cfg: UserParameters,
    *,
    job_name: str,
    file_name: str,
    py_path: Path,
    spark_version: int,
) -> dict:
    args = ToolParameters(
        job_name=job_name,
        file_name=file_name,
        file_content=py_path.read_text(encoding="utf-8"),
        spark_version=spark_version,
        user_confirmed=True,
        poll=True,
        safe_defaults=True,
    )
    return run_tool(cfg, args)


def main() -> int:
    jwt = (os.getenv("CDE_JWT") or "").strip()
    if not jwt:
        print(
            "ERROR: Set CDE_JWT (copy hadoop-jwt cookie from CDE in Chrome DevTools).",
            file=sys.stderr,
        )
        return 1

    cfg = UserParameters(
        spark3_jobs_api_url=SPARK3_URL,
        spark4_jobs_api_url=SPARK4_URL,
        tls_insecure="true",
        cde_run_enabled="true",
        cde_jwt=jwt,
    )

    results: dict[str, dict] = {}
    print("=== Spark 3 VC ===", file=sys.stderr)
    results["spark3"] = _run_one(
        cfg,
        job_name="spark3-events-etl",
        file_name="events_etl_spark3.py",
        py_path=SPARK3_PY,
        spark_version=3,
    )
    print("=== Spark 4 VC ===", file=sys.stderr)
    results["spark4"] = _run_one(
        cfg,
        job_name="spark4-events-etl",
        file_name="events_etl_spark4.py",
        py_path=SPARK4_PY,
        spark_version=4,
    )

    print(json.dumps(results, indent=2, default=str))
    ok = results["spark3"].get("ran") and results["spark4"].get("ran")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
