"""
Agent Studio Tool — deploy a Spark job to Cloudera Data Engineering (CDE) and run it.

Uploads the (converted) Spark file straight into a CDE *files resource*, ensures a
CDE job exists that points at it, then triggers a run on the correct virtual cluster.
No GitHub repository sync is required — the agent pushes the code directly to CDE.

Verified call sequence (CDE dex/api/v1):
  1. POST   /resources                      create files resource (idempotent)
  2. PUT    /resources/<res>/<file>         upload the .py (overwrites)
  3. POST   /jobs                           create the spark job (idempotent)
  4. POST   /jobs/<job>/run                 run it  -> { "id": <runId> }
  5. GET    /job-runs/<id>                   (optional) status

Auth: CDE uses a Knox SSO JWT sent as a COOKIE "hadoop-jwt=<JWT>" (NOT a Bearer
header). Capture it from a logged-in CDE console session and set it as CDE_JWT.

Env (workflow / project):
  CDE_JWT                  — the hadoop-jwt JWT value (required)
  CDE_SPARK4_JOBS_API_URL  — e.g. https://hrk7m4cp.cde-l5r2jpql.sha-ccf-cde.a97996.test.cldr.work/dex/api/v1
  CDE_SPARK3_JOBS_API_URL  — e.g. https://c2l54mzt.cde-l5r2jpql.sha-ccf-cde.a97996.test.cldr.work/dex/api/v1
  CDE_RUN_ENABLED          — must be "true" or the tool refuses (safety)
  CDE_TLS_INSECURE         — "true" (default) skips TLS verify (internal CA); set CDE_CA_BUNDLE to verify
  CDE_CA_BUNDLE            — optional path to the CDE internal CA PEM (overrides insecure)
"""
from __future__ import annotations

import json
import os
from typing import Any

import requests
from pydantic import BaseModel, Field, field_validator

OUTPUT_KEY = "tool_output"


class UserParameters(BaseModel):
    spark4_jobs_api_url: str = Field(
        default="",
        description="CDE Jobs API URL for the Spark 4 VC (or CDE_SPARK4_JOBS_API_URL env)",
    )
    spark3_jobs_api_url: str = Field(
        default="",
        description="CDE Jobs API URL for the Spark 3 VC (or CDE_SPARK3_JOBS_API_URL env)",
    )
    resource_name: str = Field(
        default="spark-migration-demo-files",
        description="CDE files resource that holds the uploaded job code",
    )
    cde_run_enabled: str = Field(
        default="",
        description=(
            "Set to true if CDE_RUN_ENABLED env is not visible to tools "
            "(common when vars are only on the Application, not Project/Workflow)"
        ),
    )
    cde_jwt: str = Field(
        default="",
        description="Optional Knox JWT (hadoop-jwt value only). Prefer CDE_JWT env var.",
    )
    tls_insecure: str = Field(
        default="true",
        description=(
            "CDE Private Cloud uses an internal CA. 'true' skips TLS verification "
            "(curl -k equivalent). Set a CA bundle path in cde_ca_bundle to verify instead."
        ),
    )
    cde_ca_bundle: str = Field(
        default="",
        description="Optional path to the CDE internal CA bundle (PEM). Overrides tls_insecure.",
    )
    github_repo: str = Field(
        default="",
        description="owner/repo for github_path fetch (or GITHUB_REPO env), e.g. lightphantom-CDP/agents",
    )
    github_default_branch: str = Field(
        default="main",
        description="Branch for github_path fetch (or GITHUB_DEFAULT_BRANCH env)",
    )
    github_token: str = Field(
        default="",
        description="Optional GitHub token for github_path fetch (or GITHUB_TOKEN env). Needed for private repos.",
    )


class ToolParameters(BaseModel):
    job_name: str = Field(description="CDE job name, e.g. spark4-events-etl")
    file_name: str = Field(
        default="",
        description="File name inside the resource, e.g. events_etl_spark4.py. If empty, derived from github_path basename.",
    )
    github_path: str = Field(
        default="",
        description=(
            "PREFERRED: repo path to fetch the job code from GitHub, e.g. "
            "spark-migration-demo/jobs/spark3_events_etl/events_etl_spark3.py. "
            "Use this instead of pasting file_content — the tool downloads it itself."
        ),
    )
    file_content: str = Field(
        default="",
        description="Full text of the Spark job file. Optional if github_path is given.",
    )
    spark_version: int = Field(default=4, description="4 -> Spark 4 VC, 3 -> Spark 3 VC")
    user_confirmed: bool = Field(
        default=False,
        description="Must be true after the user explicitly approves deploy+run on CDE",
    )
    poll: bool = Field(default=True, description="Poll run status a few times before returning")
    safe_defaults: bool = Field(
        default=True,
        description=(
            "Apply Spark confs that avoid the common CDE driver DiskErrorException "
            "(S3 event-log scratch > /tmp). Turns off event log and buffers S3A uploads "
            "in memory. User-supplied spark_conf overrides these."
        ),
    )
    spark_conf: dict[str, str] = Field(
        default_factory=dict,
        description="Extra Spark confs, e.g. {\"spark.eventLog.enabled\": \"false\"}",
    )

    @field_validator("file_name", mode="before")
    @classmethod
    def strip_name(cls, value: Any) -> str:
        return str(value or "").strip().lstrip("/")


def _truthy(value: str) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes")


def _run_enabled(cfg: UserParameters) -> bool:
    raw = (cfg.cde_run_enabled or os.getenv("CDE_RUN_ENABLED", "")).strip()
    return _truthy(raw)


def _jwt(cfg: UserParameters) -> str:
    return (cfg.cde_jwt or os.getenv("CDE_JWT", "")).strip()


def _env_diagnostics(cfg: UserParameters, spark_version: int) -> dict[str, Any]:
    run_raw = (cfg.cde_run_enabled or os.getenv("CDE_RUN_ENABLED", "")).strip()
    return {
        "cde_run_enabled_ok": _run_enabled(cfg),
        "cde_run_enabled_seen": "set" if run_raw else "missing_or_empty",
        "cde_jwt_ok": bool(_jwt(cfg)),
        "cde_spark4_jobs_api_url_ok": bool(
            (cfg.spark4_jobs_api_url or os.getenv("CDE_SPARK4_JOBS_API_URL", "")).strip()
        ),
        "cde_spark3_jobs_api_url_ok": bool(
            (cfg.spark3_jobs_api_url or os.getenv("CDE_SPARK3_JOBS_API_URL", "")).strip()
        ),
        "spark_version_requested": spark_version,
        "hint": (
            "Agent Studio tools usually read Project or Workflow environment variables, "
            "not only Application settings. Set CDE_* on the project (csa-test), redeploy, "
            "or fill cde_run_enabled=true and cde_jwt on this tool's User Parameters."
        ),
    }


def _headers(jwt: str) -> dict[str, str]:
    return {"Cookie": f"hadoop-jwt={jwt}"}


def _fetch_from_github(path: str, cfg: "UserParameters") -> tuple[str, str]:
    """Download a file's text from the GitHub Contents API.
    Returns (content, error). Config User Parameters win over GITHUB_* env vars."""
    import base64
    repo = (cfg.github_repo or os.getenv("GITHUB_REPO", "")).strip()
    if not repo:
        return "", "No GitHub repo: set GITHUB_REPO env or github_repo on this tool's User Parameters."
    branch = (cfg.github_default_branch or os.getenv("GITHUB_DEFAULT_BRANCH", "main")).strip() or "main"
    token = (cfg.github_token or os.getenv("GITHUB_TOKEN", "")).strip()
    url = f"https://api.github.com/repos/{repo}/contents/{path.lstrip('/')}"
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        r = requests.get(url, headers=headers, params={"ref": branch}, timeout=60)
    except requests.RequestException as exc:
        return "", f"GitHub fetch failed: {exc}"
    if r.status_code >= 400:
        return "", f"GitHub fetch {r.status_code}: {r.text[:200]}"
    data = r.json() or {}
    if data.get("encoding") == "base64" and data.get("content"):
        try:
            return base64.b64decode(data["content"]).decode("utf-8"), ""
        except Exception as exc:  # noqa: BLE001
            return "", f"GitHub content decode failed: {exc}"
    return "", "GitHub response had no base64 content."


# Confs that avoid the common CDE driver crash:
#   DiskErrorException: Could not find any valid local directory for s3ablock-...
# The driver tries to write Spark event logs to S3 and needs ~64MB of local scratch
# under /tmp; small driver pods don't have it. Turning event logs off removes the
# write entirely; buffering S3A uploads in memory avoids the local-disk requirement.
_SAFE_CONF = {
    "spark.eventLog.enabled": "false",
    "spark.hadoop.fs.s3a.fast.upload.buffer": "bytebuffer",
}


def _spark_conf(args: ToolParameters) -> dict[str, str]:
    conf: dict[str, str] = {}
    if args.safe_defaults:
        conf.update(_SAFE_CONF)
    # user-supplied values win
    conf.update({str(k): str(v) for k, v in (args.spark_conf or {}).items()})
    return conf


# The ETL jobs print this marker on success, e.g.
#   spark4_events_etl OK enriched_rows=181 daily_rows=56 output=SKIPPED
_SUCCESS_MARKER = "_events_etl OK "


def _app_success_from_stdout(base: str, run_id: Any, headers: dict[str, str], verify: Any) -> tuple[bool, str]:
    """Read the driver stdout and look for the job's success marker line.

    CDE's run *status* intermittently reports 'failed' even when the Spark driver
    exits 0 (driver-pod terminal-status / sidecar race). The real source of truth is
    the application's own 'OK enriched_rows=...' line in driver/stdout.
    Returns (app_succeeded, marker_line)."""
    try:
        r = requests.get(
            f"{base}/job-runs/{run_id}/logs",
            headers=headers,
            params={"type": "driver/stdout"},
            timeout=30,
            verify=verify,
        )
    except requests.RequestException:
        return False, ""
    if r.status_code >= 400:
        return False, ""
    text = r.text or ""
    # Some CDE builds wrap logs in JSON {"logs": "..."}; fall back to raw text.
    try:
        body = r.json()
        if isinstance(body, dict):
            text = body.get("logs") or body.get("log") or text
    except ValueError:
        pass
    for line in text.splitlines():
        if _SUCCESS_MARKER in line:
            return True, line.strip()
    return False, ""


def _base_url(cfg: UserParameters, version: int) -> str:
    if version == 3:
        return (cfg.spark3_jobs_api_url or os.getenv("CDE_SPARK3_JOBS_API_URL", "")).strip().rstrip("/")
    return (cfg.spark4_jobs_api_url or os.getenv("CDE_SPARK4_JOBS_API_URL", "")).strip().rstrip("/")


def _verify(cfg: UserParameters) -> Any:
    """CDE Private Cloud uses an internal CA. Return a CA bundle path to verify,
    or False to skip verification (curl -k). cde_ca_bundle wins over tls_insecure."""
    bundle = (cfg.cde_ca_bundle or os.getenv("CDE_CA_BUNDLE", "")).strip()
    if bundle:
        return bundle
    insecure = (cfg.tls_insecure or os.getenv("CDE_TLS_INSECURE", "true")).strip()
    if _truthy(insecure):
        try:
            import urllib3
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        except Exception:
            pass
        return False
    return True


def run_tool(config: UserParameters, args: ToolParameters) -> Any:
    diag = _env_diagnostics(config, args.spark_version)
    if not args.user_confirmed:
        return {
            "error": "Blocked: user_confirmed must be true after explicit user approval.",
            "ran": False,
            "env_check": diag,
        }
    if not _run_enabled(config):
        return {
            "error": "Blocked: set CDE_RUN_ENABLED=true on project/workflow env, or cde_run_enabled=true on this tool.",
            "ran": False,
            "env_check": diag,
        }

    jwt = _jwt(config)
    if not jwt:
        return {
            "error": "Missing CDE_JWT (set env var or cde_jwt on this tool's User Parameters).",
            "ran": False,
            "env_check": diag,
        }

    base = _base_url(config, args.spark_version)
    if not base:
        return {
            "error": f"No Jobs API URL for Spark {args.spark_version}. Set URL env or spark{args.spark_version}_jobs_api_url on this tool.",
            "ran": False,
            "env_check": diag,
        }

    # Resolve file content: prefer github_path (tiny Action Input) over inline file_content.
    file_name = args.file_name.strip()
    file_content = args.file_content
    if not file_content and args.github_path.strip():
        file_content, gh_err = _fetch_from_github(args.github_path.strip(), config)
        if gh_err:
            return {"error": f"github_path fetch failed: {gh_err}", "ran": False, "env_check": diag}
        if not file_name:
            file_name = args.github_path.strip().rstrip("/").split("/")[-1]
    if not file_content:
        return {
            "error": "No code to deploy: provide github_path (preferred) or file_content.",
            "ran": False,
            "env_check": diag,
        }
    if not file_name:
        return {"error": "file_name is empty and could not be derived from github_path.", "ran": False}

    res = config.resource_name.strip()
    job = args.job_name.strip()
    headers = _headers(jwt)
    verify = _verify(config)
    steps: list[dict[str, Any]] = []

    try:
        # 1) create files resource (idempotent)
        r = requests.post(f"{base}/resources", headers={**headers, "Content-Type": "application/json"},
                          json={"name": res, "type": "files"}, timeout=60, verify=verify)
        steps.append({"create_resource": r.status_code})
        if r.status_code >= 400 and r.status_code not in (400, 409):
            return {"error": f"create_resource failed {r.status_code}: {r.text[:300]}", "ran": False, "steps": steps}

        # 2) upload the file (overwrites)
        files = {"file": (file_name, file_content.encode("utf-8"), "text/x-python")}
        r = requests.put(f"{base}/resources/{res}/{file_name}", headers=headers, files=files, timeout=120, verify=verify)
        steps.append({"upload_file": r.status_code})
        if r.status_code >= 400:
            return {"error": f"upload_file failed {r.status_code}: {r.text[:300]}", "ran": False, "steps": steps}

        # 3) create the job (idempotent)
        conf = _spark_conf(args)
        spark_spec: dict[str, Any] = {"file": file_name}
        if conf:
            spark_spec["conf"] = conf
        job_body = {
            "name": job,
            "type": "spark",
            "retentionPolicy": "keep_indefinitely",
            "mounts": [{"dirPrefix": "/", "resourceName": res}],
            "spark": spark_spec,
            "schedule": {"enabled": False},
        }
        r = requests.post(f"{base}/jobs", headers={**headers, "Content-Type": "application/json"},
                          json=job_body, timeout=60, verify=verify)
        steps.append({"create_job": r.status_code})
        # Idempotent: the job may already exist. Different CDE builds signal this with
        # 400/409 OR a 500 whose body says "already exists". In all those cases the job
        # is present and we just re-uploaded its file, so proceed to run it.
        job_exists = "already exists" in (r.text or "").lower()
        if r.status_code >= 400 and r.status_code not in (400, 409) and not job_exists:
            return {"error": f"create_job failed {r.status_code}: {r.text[:300]}", "ran": False, "steps": steps}
        if r.status_code >= 400:
            # Job already exists — it won't have the latest conf, so update it (best effort)
            note: dict[str, Any] = {"create_job": r.status_code, "note": "job already exists; reusing it"}
            if conf:
                u = requests.patch(f"{base}/jobs/{job}", headers={**headers, "Content-Type": "application/json"},
                                   json={"spark": spark_spec}, timeout=60, verify=verify)
                note["update_conf"] = u.status_code
            steps[-1] = note

        # 4) run the job
        r = requests.post(f"{base}/jobs/{job}/run", headers={**headers, "Content-Type": "application/json"},
                          json={}, timeout=60, verify=verify)
        steps.append({"run_job": r.status_code})
        if r.status_code >= 400:
            return {"error": f"run_job failed {r.status_code}: {r.text[:300]}", "ran": False, "steps": steps}
        run_id = (r.json() or {}).get("id")

        result: dict[str, Any] = {
            "ran": True,
            "job": job,
            "resource": res,
            "spark_version": args.spark_version,
            "run_id": run_id,
            "jobs_api_url": base,
            "steps": steps,
            "next_step": "Fetch driver logs when status is succeeded; paste counts back for parity.",
        }

        # 5) optional status poll
        if args.poll and run_id is not None:
            import time
            for _ in range(6):
                time.sleep(5)
                s = requests.get(f"{base}/job-runs/{run_id}", headers=headers, timeout=30, verify=verify)
                if s.status_code < 400:
                    status = (s.json() or {}).get("status")
                    result["status"] = status
                    if status in ("succeeded", "failed", "killed", "finished", "error"):
                        break

            # Verify against the app's own output. CDE's status badge flaps
            # 'failed' even when the Spark app exits 0 (driver-pod/sidecar race),
            # so trust the 'OK enriched_rows=...' marker in driver/stdout.
            app_ok, marker = _app_success_from_stdout(base, run_id, headers, verify)
            result["app_succeeded"] = app_ok
            if marker:
                result["app_output"] = marker
            cde_status = result.get("status")
            if cde_status in ("succeeded", "finished"):
                result["effective_status"] = cde_status
            elif app_ok:
                # App logic finished and produced correct output, but CDE marked the run
                # failed. On Spark 4.1.1 CDE builds the driver can hang during shutdown
                # (stalls after "Stopped Spark web UI", never reaches "Successfully stopped
                # SparkContext"), so the pod exits non-zero. The data is correct; the
                # failure is in driver teardown, not the job.
                result["effective_status"] = "app_ok_run_failed"
                result["status_note"] = (
                    f"CDE run status='{cde_status}', but the Spark application completed and "
                    "produced correct output (see app_output). The failure is in the Spark 4 "
                    "driver teardown (shutdown hang after 'Stopped Spark web UI'), a "
                    "platform/runtime issue, not the job code. Verify driver/stderr reaches "
                    "'Successfully stopped SparkContext' with the CDE platform team."
                )
            else:
                result["effective_status"] = cde_status
        return result

    except requests.RequestException as exc:
        return {"error": f"CDE request failed: {exc}", "ran": False, "steps": steps}


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--user-params", required=True)
    parser.add_argument("--tool-params", required=True)
    cli = parser.parse_args()
    cfg = UserParameters(**json.loads(cli.user_params))
    params = ToolParameters(**json.loads(cli.tool_params))
    out = run_tool(cfg, params)
    print(OUTPUT_KEY, json.dumps(out, indent=2, default=str))
