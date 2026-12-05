#!/usr/bin/env python3
"""CAI Application — MediShield LLM Gateway dashboard.

Read-only console over the gateway usage log that llm-gateway/usage_logger.py writes
(one JSON line per model call). Shows per-agent requests, tokens, estimated spend vs
budget, and rate-limit (429) events — the OWASP LLM06 (Unbounded Consumption) story.

It holds no model credentials and never calls the proxy; it only reads the log file,
the same separation-of-duties pattern as agent-monitor-ui.

Env vars:
  LLM_GATEWAY_USAGE_LOG   usage log (default /home/cdsw/llm-gateway/usage_log.jsonl)
  LLM_GATEWAY_LIMITS      JSON map alias -> {rpm,tpm,max_budget_usd}; fills limits when a
                          log line predates them (optional)
  LLM_GATEWAY_WINDOW      recent calls kept for the chart/tables (default 400)
  LLM_GATEWAY_UI_DIR      app root override (CAI/PBJ)
  LLM_GATEWAY_UI_PORT     local dev port
"""
from __future__ import annotations

import json
import os
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, render_template

_DIR_NAME = "llm-gateway-ui"


def _is_valid_app_dir(path: Path) -> bool:
    return (path / "app.py").exists() and (path / "templates" / "index.html").is_file()


def _resolve_app_dir() -> Path:
    candidates: list[Path] = []
    override = os.getenv("LLM_GATEWAY_UI_DIR", "").strip()
    if override:
        candidates.append(Path(override).expanduser())
    try:
        candidates.append(Path(__file__).resolve().parent)
    except NameError:
        pass
    project = os.getenv("CDSW_PROJECT", "").strip()
    if project:
        candidates.append(Path(f"/home/cdsw/{project}/{_DIR_NAME}"))
        candidates.append(Path(f"/home/cdsw/{project}/cai-applications/{_DIR_NAME}"))
    candidates.extend(
        [
            Path.cwd() / _DIR_NAME,
            Path.cwd() / "cai-applications" / _DIR_NAME,
            Path.cwd(),
            Path(f"/home/cdsw/{_DIR_NAME}"),
            Path(f"/home/cdsw/cai-applications/{_DIR_NAME}"),
        ]
    )
    for path in candidates:
        if _is_valid_app_dir(path):
            return path.resolve()
    return Path.cwd().resolve()


_APP_DIR = _resolve_app_dir()

APP = Flask(__name__, template_folder=str(_APP_DIR / "templates"))

_FAIL_STATUSES = {"rate_limited", "budget_exceeded", "error"}


def usage_log_path() -> Path:
    override = os.getenv("LLM_GATEWAY_USAGE_LOG", "").strip()
    if override:
        return Path(override).expanduser()
    return Path("/home/cdsw/llm-gateway/usage_log.jsonl")


def limits_override() -> dict[str, dict[str, float]]:
    raw = os.getenv("LLM_GATEWAY_LIMITS", "").strip()
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except Exception:
        return {}


def window_size() -> int:
    try:
        return max(20, int(os.getenv("LLM_GATEWAY_WINDOW", "400")))
    except ValueError:
        return 400


def read_calls(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    calls: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                calls.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return calls


def _num(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _fmt_ts(ts: Any) -> str:
    return str(ts or "")


def summarize(calls: list[dict[str, Any]]) -> dict[str, Any]:
    overrides = limits_override()
    win = window_size()
    recent = calls[-win:]

    total_requests = len(calls)
    rate_limited = sum(1 for c in calls if c.get("status") == "rate_limited")
    budget_exceeded = sum(1 for c in calls if c.get("status") == "budget_exceeded")
    errors = sum(1 for c in calls if c.get("status") == "error")
    total_tokens = sum(int(_num(c.get("total_tokens"))) for c in calls)
    total_cost = sum(_num(c.get("cost_usd")) for c in calls)

    agents: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "requests": 0, "success": 0, "rate_limited": 0, "budget_exceeded": 0,
            "errors": 0, "tokens": 0, "cost": 0.0,
            "rpm_limit": None, "tpm_limit": None, "max_budget_usd": None, "model": None,
        }
    )
    for c in calls:
        name = c.get("agent") or c.get("model") or "unknown"
        a = agents[name]
        a["requests"] += 1
        status = c.get("status", "success")
        if status in a:
            a[status] += 1
        else:
            a["success"] += 1
        a["tokens"] += int(_num(c.get("total_tokens")))
        a["cost"] += _num(c.get("cost_usd"))
        a["model"] = c.get("model") or a["model"]
        for cap in ("rpm_limit", "tpm_limit", "max_budget_usd"):
            if c.get(cap) is not None:
                a[cap] = c.get(cap)

    agent_rows = []
    for name in sorted(agents):
        a = agents[name]
        ov = overrides.get(name, {})
        rpm = a["rpm_limit"] if a["rpm_limit"] is not None else ov.get("rpm")
        tpm = a["tpm_limit"] if a["tpm_limit"] is not None else ov.get("tpm")
        budget = a["max_budget_usd"] if a["max_budget_usd"] is not None else ov.get("max_budget_usd")
        budget_pct = round(100 * a["cost"] / budget, 1) if budget else None
        agent_rows.append(
            {
                "agent": name, "model": a["model"], "requests": a["requests"],
                "success": a["success"], "rate_limited": a["rate_limited"],
                "budget_exceeded": a["budget_exceeded"], "errors": a["errors"],
                "tokens": a["tokens"], "cost": round(a["cost"], 4),
                "rpm_limit": rpm, "tpm_limit": tpm, "max_budget_usd": budget,
                "budget_pct": budget_pct,
            }
        )

    series = [
        {
            "ts": _fmt_ts(c.get("ts")), "agent": c.get("agent") or c.get("model"),
            "tokens": int(_num(c.get("total_tokens"))), "status": c.get("status", "success"),
        }
        for c in recent
    ]

    out_recent = []
    for c in reversed(recent[-25:]):
        out_recent.append(
            {
                "ts": _fmt_ts(c.get("ts")), "agent": c.get("agent") or c.get("model"),
                "model": c.get("model"), "status": c.get("status", "success"),
                "http_status": c.get("http_status"),
                "prompt_tokens": c.get("prompt_tokens"),
                "completion_tokens": c.get("completion_tokens"),
                "total_tokens": c.get("total_tokens"),
                "cost_usd": c.get("cost_usd"), "latency_ms": c.get("latency_ms"),
            }
        )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "log_path": str(usage_log_path()),
        "total_requests": total_requests,
        "kpis": {
            "requests": total_requests,
            "rate_limited": rate_limited,
            "budget_exceeded": budget_exceeded,
            "errors": errors,
            "tokens": total_tokens,
            "cost": round(total_cost, 4),
            "blocked": rate_limited + budget_exceeded,
        },
        "agents": agent_rows,
        "series": series,
        "recent": out_recent,
    }


@APP.get("/")
def index():
    template_path = _APP_DIR / "templates" / "index.html"
    if not template_path.is_file():
        return (
            f"UI template missing: {template_path}\n"
            "Upload templates/index.html or fix LLM_GATEWAY_UI_DIR, then restart.",
            500,
            {"Content-Type": "text/plain; charset=utf-8"},
        )
    return render_template("index.html")


@APP.get("/api/summary")
def api_summary():
    return jsonify(summarize(read_calls(usage_log_path())))


@APP.get("/health")
@APP.get("/healthcheck")
def health():
    path = usage_log_path()
    return jsonify(
        {
            "status": "ok",
            "app_dir": str(_APP_DIR),
            "usage_log": str(path),
            "log_exists": path.is_file(),
            "window": window_size(),
        }
    )


def _flask_host_port() -> tuple[str, int]:
    if os.getenv("LLM_GATEWAY_UI_PORT"):
        return os.getenv("CDSW_APP_HOST", "127.0.0.1"), int(os.environ["LLM_GATEWAY_UI_PORT"])
    readonly = os.getenv("CDSW_READONLY_PORT", "").strip()
    if readonly:
        return "127.0.0.1", int(readonly)
    editor = os.getenv("ML_RUNTIME_EDITOR", "").lower()
    try:
        get_ipython()  # type: ignore[name-defined]
        in_pbj = True
    except NameError:
        in_pbj = False
    if "pbj" in editor or in_pbj:
        return "127.0.0.1", 8090
    return os.getenv("CDSW_APP_HOST", "0.0.0.0"), int(os.getenv("CDSW_APP_PORT", "8090"))


def main() -> None:
    host, port = _flask_host_port()
    print(f"MediShield LLM Gateway dashboard starting on {host}:{port}")
    print(f"  app_dir : {_APP_DIR}")
    print(f"  log     : {usage_log_path()}")
    APP.run(host=host, port=port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
