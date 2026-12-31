"""Platform capability register.

Each AWC / CCF capability the design depends on is listed with its verification status and the
fallback LII uses until it is verified. Status values are overridden per environment with
``LII_CAP_<KEY>=verified|unavailable`` once checked (see docs/CAPABILITY-VERIFICATION.md).
"""

from __future__ import annotations

import os
import shutil
from typing import Any

PLATFORM_CAPABILITIES: dict[str, dict[str, str]] = {
    "agent_studio_ui": {"name": "AWC Agent Studio 2.0 (create/configure agents)", "status": "verified",
                        "fallback": "-"},
    "mlflow_ui": {"name": "Native MLflow 3.17.2 tracing UI", "status": "verified", "fallback": "-"},
    "llm_judge_ui": {"name": "Native LLM Judge interface", "status": "verified", "fallback": "-"},
    "ccf_access": {"name": "Cloudera Cloud Factory access", "status": "pending",
                   "fallback": "Run the Helm chart on any conformant Kubernetes cluster or docker compose"},
    "ccf_custom_helm": {"name": "Custom Helm application deployment on CCF", "status": "pending",
                        "fallback": "External Kubernetes cluster with network path to AWC"},
    "awc_inference_endpoint": {"name": "AWC inference endpoint (OpenAI-compatible) configuration", "status": "pending",
                               "fallback": "SimulatedLLM for the reference runtime; agents in Agent Studio use the UI-configured model"},
    "agent_studio_api": {"name": "Programmatic access to Agent Studio", "status": "pending",
                         "fallback": "Agent Studio tools call the LII tool gateway; catalog exported manually for scanning"},
    "mlflow_api": {"name": "Programmatic access to MLflow (search_traces, log_feedback)", "status": "pending",
                   "fallback": "Tool-gateway telemetry is evaluated directly; assessments kept in LII"},
    "continuous_evaluation": {"name": "Automatic continuous evaluation (scheduled judges on new traces)", "status": "pending",
                              "fallback": "LII monitor evaluates every gateway call; MLflow poller script for trace pulls"},
    "admin_session_cancel": {"name": "Administrative cancellation of a running Agent Studio session", "status": "pending",
                             "fallback": "Session quarantine at the LII tool gateway (all tool calls denied) + manual runbook"},
    "session_revocation": {"name": "Permanent session revocation in Agent Studio", "status": "pending",
                           "fallback": "Permanent revoke control at the LII gateway; session id never re-admitted"},
    "mcp_containment_api": {"name": "Programmatic MCP tool disable in Agent Studio", "status": "pending",
                            "fallback": "Tool disabled at the LII gateway; manual removal from the workflow per runbook"},
    "deployment_switching": {"name": "Automated switch to a validated agent/workflow version", "status": "pending",
                             "fallback": "Recovery plan + manual redeploy of the approved workflow version"},
    "telemetry_export": {"name": "External telemetry and audit export from AWC", "status": "pending",
                         "fallback": "LII forwards its own events to Wazuh; OTel export from LII services"},
}


def platform_capabilities() -> list[dict[str, str]]:
    out = []
    for key, cap in PLATFORM_CAPABILITIES.items():
        status = os.getenv(f"LII_CAP_{key.upper()}", cap["status"])
        out.append({"key": key, **cap, "status": status})
    return out


def runtime_capabilities(platform: Any) -> dict[str, Any]:
    s = platform.settings
    return {
        "llm": platform.llm.name,
        "embeddings": type(platform.vectors.embedder).__name__,
        "qdrant": "in-memory" if s.qdrant_location == ":memory:" else s.qdrant_location,
        "mlflow": platform.mlflow.capabilities() if platform.mlflow else {"configured": False},
        "otel": bool(platform.otel and platform.otel.enabled),
        "llm_guard": platform.injection.llm_guard_enabled,
        "cisco_mcp_scanner": {"enabled": s.use_mcp_scanner, "binary": shutil.which("mcp-scanner") is not None},
        "siem_transports": platform.siem.transports,
        "ingest_mode": s.ingest_mode,
        "incident_threshold": s.incident_threshold,
    }
