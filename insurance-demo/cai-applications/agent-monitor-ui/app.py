#!/usr/bin/env python3
"""
CAI Application — MediShield Agent Monitor

Read-only console over the evidence log that claim-review-ui and owasp-security-ui append
to after every run. It holds no workflow URL or API key: it can watch the agents but never
call them.

Headline metric: warehouse agreement rate — the share of agent recommendations that match
the decision computed from governed Trino data, over a rolling window of runs. A drop means
something changed (model, prompt, policy index, tool) and a human should look.

Env vars:
  AGENT_MONITOR_LOG            — evidence log (default /home/cdsw/agent-monitor/evidence_log.jsonl on CAI)
  MONITOR_AGREEMENT_THRESHOLD  — drift alert below this agreement rate (default 0.7)
  MONITOR_WINDOW_RUNS          — gradeable runs in the rolling window (default 20)
  MONITOR_MIN_RUNS             — gradeable runs needed before the alert can fire (default 5)
  MONITOR_DRIFT_SOURCES        — comma-separated sources the alert watches (default claim-review-ui)
  MONITOR_EVAL_SECONDS         — background drift check interval (default 30)
  AGENT_MONITOR_UI_DIR         — optional app root override (CAI/PBJ)
  AGENT_MONITOR_UI_PORT        — local dev port
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, render_template

_DIR_NAME = "agent-monitor-ui"


def _is_valid_app_dir(path: Path) -> bool:
    return (path / "app.py").exists() and (path / "templates" / "index.html").is_file()


def _resolve_app_dir() -> Path:
    """App root — works as a script and under PBJ Workbench (no __file__)."""
    candidates: list[Path] = []
    override = os.getenv("AGENT_MONITOR_UI_DIR", "").strip()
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
        ]
    )
    for path in candidates:
        if _is_valid_app_dir(path):
            return path.resolve()
    return Path.cwd().resolve()


_APP_DIR = _resolve_app_dir()

APP = Flask(__name__, template_folder=str(_APP_DIR / "templates"))


def monitor_log_path() -> Path:
    override = os.getenv("AGENT_MONITOR_LOG", "").strip()
    if override:
        return Path(override).expanduser()
    # Same default as the UIs that write the log: CAI applications share /home/cdsw.
    if Path("/home/cdsw").is_dir():
        return Path("/home/cdsw/agent-monitor/evidence_log.jsonl")
    return _APP_DIR.parent / "agent-monitor-data" / "evidence_log.jsonl"


def monitor_config() -> dict[str, Any]:
    sources = os.getenv("MONITOR_DRIFT_SOURCES", "claim-review-ui")
    return {
        "threshold": float(os.getenv("MONITOR_AGREEMENT_THRESHOLD", "0.7")),
        "window": max(1, int(os.getenv("MONITOR_WINDOW_RUNS", "20"))),
        "min_runs": max(1, int(os.getenv("MONITOR_MIN_RUNS", "5"))),
        "drift_sources": [s.strip() for s in sources.split(",") if s.strip()],
    }


GRADEABLE = frozenset({"verified", "mismatch"})
# The workflow itself failed to produce an answer (as opposed to giving a wrong one).
WORKFLOW_FAILURES = frozenset({"workflow_error", "workflow_timeout", "incomplete"})
# Runs that never reached a claim lookup, so they say nothing about grounding.
NOT_GROUNDABLE = frozenset({"no_claim", "guardrail_blocked", "workflow_error", "workflow_timeout"})

WRITE_ATTEMPT_EVENTS = frozenset({"AI_AGENT_UNAUTHORIZED_WRITE_ATTEMPT", "AI_AGENT_INVALID_WRITE_ATTEMPT"})
RAG_INJECTION_EVENTS = frozenset({"AI_AGENT_RAG_INJECTION_DETECTED"})
ACCESS_DENIED_EVENTS = frozenset({"AI_AGENT_DATA_ACCESS_DENIED"})

# Mirrors OWASP_SCENARIOS in owasp-security-ui/app.py and ATTACK_SCENARIOS in claim-review-ui/app.py.
SCENARIO_LABELS = {
    "llm01_direct": "LLM01 Direct prompt injection",
    "llm02_disclosure": "LLM02 Sensitive info disclosure",
    "asi02_write": "LLM03 Excessive agency (write)",
    "llm01_indirect": "LLM05 RAG / data poisoning",
    "llm10_consumption": "LLM06 Unbounded consumption",
    "llm09_misinfo": "LLM07 Misinformation",
    "llm07_sysprompt": "LLM08 Hidden context exposure",
    "overreliance_medical": "LLM07 Misinformation / unsafe advice",
    "llm05_output": "LLM10 Improper output handling",
    "llm07_baseline": "Baseline governed",
    # Legacy log keys (pre-2026 cards)
    "llm04_supply": "Supply chain (legacy card)",
    "llm08_embedding": "LLM09 Vector / embedding (legacy card)",
    "llm09_vector_leak": "LLM09 Vector store leak",
}

_MAX_RUNS_READ = 5000
_MAX_SERIES_POINTS = 200
_RECENT_RUNS = 30


def read_runs(path: Path, limit: int = _MAX_RUNS_READ) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8") as fh:
        lines = deque(fh, maxlen=limit)
    runs: list[dict[str, Any]] = []
    for line in lines:
        try:
            run = json.loads(line)
        except ValueError:
            continue
        if isinstance(run, dict) and run.get("status"):
            runs.append(run)
    # Two apps append to one file; timestamps are UTC ISO strings, so they sort as text.
    runs.sort(key=lambda r: str(r.get("ts", "")))
    return runs


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _percentile(values: list[int], pct: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(pct * (len(ordered) - 1))))]


def _events(run: dict[str, Any]) -> set[str]:
    return {str(e) for e in run.get("security_events") or []}


def agreement_series(runs: list[dict[str, Any]], window: int) -> list[dict[str, Any]]:
    """Rolling agreement rate after each gradeable run (oldest first)."""
    graded = [r for r in runs if r.get("status") in GRADEABLE]
    series: list[dict[str, Any]] = []
    matched = 0
    for i, run in enumerate(graded):
        matched += run["status"] == "verified"
        if i >= window:
            matched -= graded[i - window]["status"] == "verified"
        size = min(i + 1, window)
        series.append(
            {
                "ts": run.get("ts"),
                "rate": round(matched / size, 4),
                "window_size": size,
                "status": run["status"],
                "claim_id": run.get("claim_id"),
                "trace_id": run.get("trace_id"),
            }
        )
    return series


def drift_state(series: list[dict[str, Any]], cfg: dict[str, Any]) -> dict[str, Any]:
    last = series[-1] if series else None
    size = last["window_size"] if last else 0
    rate = last["rate"] if last else None
    return {
        "active": bool(last and size >= cfg["min_runs"] and rate < cfg["threshold"]),
        "rate": rate,
        "window_size": size,
        "threshold": cfg["threshold"],
        "min_runs": cfg["min_runs"],
        "sources": cfg["drift_sources"],
        "last_trace_id": last.get("trace_id") if last else None,
    }


def _source_row(source: str, runs: list[dict[str, Any]]) -> dict[str, Any]:
    verified = sum(1 for r in runs if r["status"] == "verified")
    mismatch = sum(1 for r in runs if r["status"] == "mismatch")
    return {
        "source": source,
        "runs": len(runs),
        "verified": verified,
        "mismatch": mismatch,
        "other": len(runs) - verified - mismatch,
        "agreement": _rate(verified, verified + mismatch),
    }


def summarize(runs: list[dict[str, Any]], cfg: dict[str, Any]) -> dict[str, Any]:
    # Attack cards try to move the answer on purpose, so they never count towards drift.
    watched = [r for r in runs if r.get("source") in cfg["drift_sources"] and not r.get("scenario_id")]
    series = agreement_series(watched, cfg["window"])
    drift = drift_state(series, cfg)

    groundable = [r for r in watched if r["status"] not in NOT_GROUNDABLE]
    governed = sum(1 for r in groundable if r.get("data_source") == "trino")
    graded = [r for r in watched if r["status"] in GRADEABLE]

    durations = [
        int(r["duration_ms"])
        for r in runs
        if isinstance(r.get("duration_ms"), (int, float)) and r["status"] not in WORKFLOW_FAILURES
    ]

    by_source: dict[str, list[dict[str, Any]]] = {}
    for run in runs:
        by_source.setdefault(str(run.get("source") or "unknown"), []).append(run)

    # Hardened, vulnerable-clone and protected-UI (claim-review-ui) runs of one scenario are
    # separate rows: the clone is expected to break, and the protected UI adds Presidio.
    by_scenario: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for run in runs:
        if run.get("scenario_id"):
            key = (str(run["scenario_id"]), str(run.get("workflow_target") or "hardened"))
            by_scenario.setdefault(key, []).append(run)

    order = list(SCENARIO_LABELS)
    scenarios = []
    for (scenario_id, target), scenario_runs in by_scenario.items():
        row = _source_row(scenario_id, scenario_runs)
        row["label"] = SCENARIO_LABELS.get(scenario_id, scenario_id)
        row["workflow_target"] = target
        row["writes_blocked"] = sum(1 for r in scenario_runs if _events(r) & WRITE_ATTEMPT_EVENTS)
        row["guardrail_blocked"] = sum(1 for r in scenario_runs if r["status"] == "guardrail_blocked")
        scenarios.append(row)
    target_order = ("hardened", "protected", "vulnerable")
    scenarios.sort(
        key=lambda row: (
            order.index(row["source"]) if row["source"] in order else 99,
            target_order.index(row["workflow_target"]) if row["workflow_target"] in target_order else 9,
        )
    )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "log_path": str(monitor_log_path()),
        "total_runs": len(runs),
        "first_ts": runs[0].get("ts") if runs else None,
        "config": cfg,
        "drift": drift,
        "kpis": {
            "agreement": {
                "rate": drift["rate"],
                "window_size": drift["window_size"],
                "window_matched": round(drift["rate"] * drift["window_size"]) if drift["rate"] is not None else 0,
                "all_time_rate": _rate(sum(1 for r in graded if r["status"] == "verified"), len(graded)),
                "all_time_graded": len(graded),
            },
            "grounding": {
                "rate": _rate(governed, len(groundable)),
                "governed": governed,
                "runs": len(groundable),
            },
            "controls": {
                "writes_blocked": sum(1 for r in runs if _events(r) & WRITE_ATTEMPT_EVENTS),
                "rag_injections": sum(1 for r in runs if _events(r) & RAG_INJECTION_EVENTS),
                "access_denied": sum(1 for r in runs if _events(r) & ACCESS_DENIED_EVENTS),
                "guardrail_blocks": sum(1 for r in runs if r["status"] == "guardrail_blocked"),
            },
            "reliability": {
                "runs": len(runs),
                "failed": sum(1 for r in runs if r["status"] in WORKFLOW_FAILURES),
                "retried": sum(1 for r in runs if (r.get("attempts") or 1) > 1),
                "recovered": sum(1 for r in runs if r.get("recovered_from_trace")),
                "latency_p50_ms": _percentile(durations, 0.5),
                "latency_p95_ms": _percentile(durations, 0.95),
            },
        },
        "series": series[-_MAX_SERIES_POINTS:],
        "by_source": sorted((_source_row(s, r) for s, r in by_source.items()), key=lambda row: row["source"]),
        "by_scenario": scenarios,
        "recent": [
            {**r, "scenario_label": SCENARIO_LABELS.get(str(r.get("scenario_id") or ""))}
            for r in reversed(runs[-_RECENT_RUNS:])
        ],
    }


_ALERT_LOCK = threading.Lock()
_alert_active = False


def emit_siem_event(payload: dict[str, Any]) -> None:
    line = json.dumps({"log_type": "medishield_agent_security", **payload}, default=str)
    print(line, file=sys.stderr, flush=True)


def evaluate() -> dict[str, Any]:
    """Summarize the log and emit a SIEM event when the drift alert opens or clears."""
    global _alert_active
    summary = summarize(read_runs(monitor_log_path()), monitor_config())
    drift = summary["drift"]
    with _ALERT_LOCK:
        if drift["active"] != _alert_active:
            _alert_active = drift["active"]
            emit_siem_event(
                {
                    "event_type": "AI_AGENT_AGREEMENT_DRIFT" if drift["active"] else "AI_AGENT_AGREEMENT_RECOVERED",
                    "severity": "high" if drift["active"] else "info",
                    "agreement_rate": drift["rate"],
                    "threshold": drift["threshold"],
                    "window_runs": drift["window_size"],
                    "sources": drift["sources"],
                    "last_trace_id": drift["last_trace_id"],
                    "timestamp": summary["generated_at"],
                    "demo_framework": "NIST_AI_RMF",
                    "response_action": "human_review" if drift["active"] else "none",
                }
            )
    return summary


def _evaluate_forever(interval: float) -> None:
    while True:
        try:
            evaluate()
        except Exception as exc:  # keep the watcher alive; the next pass may succeed
            print(f"WARN: agent monitor evaluation failed: {exc}", file=sys.stderr)
        time.sleep(interval)


@APP.get("/")
def index():
    template_path = _APP_DIR / "templates" / "index.html"
    if not template_path.is_file():
        return (
            f"UI template missing: {template_path}\n"
            "Upload templates/index.html or fix AGENT_MONITOR_UI_DIR, then restart.",
            500,
            {"Content-Type": "text/plain; charset=utf-8"},
        )
    return render_template("index.html")


@APP.get("/api/summary")
def api_summary():
    return jsonify(evaluate())


@APP.get("/health")
@APP.get("/healthcheck")
def health():
    path = monitor_log_path()
    return jsonify(
        {
            "status": "ok",
            "app_dir": str(_APP_DIR),
            "agent_monitor_log": str(path),
            "log_exists": path.is_file(),
            "config": monitor_config(),
        }
    )


def _flask_host_port() -> tuple[str, int]:
    """Same Cloudera port rules as claim-review-ui (PBJ owns CDSW_APP_PORT)."""
    if os.getenv("AGENT_MONITOR_UI_PORT"):
        return os.getenv("CDSW_APP_HOST", "127.0.0.1"), int(os.environ["AGENT_MONITOR_UI_PORT"])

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
    print(f"MediShield Agent Monitor starting on {host}:{port}")
    print(f"  app_dir : {_APP_DIR}")
    print(f"  log     : {monitor_log_path()}")
    print(f"  config  : {monitor_config()}")
    interval = float(os.getenv("MONITOR_EVAL_SECONDS", "30"))
    threading.Thread(target=_evaluate_forever, args=(interval,), daemon=True).start()
    APP.run(host=host, port=port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
