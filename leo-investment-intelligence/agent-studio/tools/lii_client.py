"""Shared client used by every LII Agent Studio tool.

Each tool forwards its call to the LII tool gateway, which enforces containment (revoked sessions,
disabled tools, quarantined documents) and records telemetry for the security monitor. The tool also
sends the SHA-256 of its own manifest so the gateway can detect a tool definition that was modified in
Agent Studio after approval.
"""

from __future__ import annotations

import hashlib
import json
import os
from typing import Any

import httpx
from pydantic import BaseModel, Field

OUTPUT_KEY = "tool_output"
CANONICAL_FIELDS = ("name", "server", "version", "description", "input_schema")


class GatewayConfig(BaseModel):
    lii_api_url: str = Field(default="", description="LII backend base URL, e.g. https://lii.<ccf-domain>. Empty = env LII_API_URL.")
    lii_tool_token: str = Field(default="", description="Service token for the tool gateway. Prefer env LII_TOOL_TOKEN.")
    session_env_var: str = Field(default="LII_SESSION_ID",
                                 description="Env var holding the LII session id, if Agent Studio exposes one to tools.")
    trace_env_var: str = Field(default="MLFLOW_TRACE_ID", description="Env var holding the current trace id, if exposed.")
    timeout_seconds: float = Field(default=30.0)


def canonical_hash(manifest: dict[str, Any]) -> str:
    blob = json.dumps({k: manifest.get(k) for k in CANONICAL_FIELDS}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def call_gateway(config: GatewayConfig, manifest: dict[str, Any], args: dict[str, Any], session_id: str = "") -> dict[str, Any]:
    base = (config.lii_api_url or os.getenv("LII_API_URL", "")).rstrip("/")
    token = config.lii_tool_token or os.getenv("LII_TOOL_TOKEN", "")
    session = session_id or os.getenv(config.session_env_var, "")
    if not base or not token:
        return {"error": "LII gateway not configured (lii_api_url / LII_TOOL_TOKEN)"}
    if not session:
        return {"error": "No LII session id: pass session_id or expose it via " + config.session_env_var}
    body = {
        "session_id": session,
        "trace_id": os.getenv(config.trace_env_var) or None,
        "args": args,
        "tool_sha256": canonical_hash(manifest),
    }
    try:
        resp = httpx.post(f"{base}/api/tools/{manifest['name']}", json=body,
                          headers={"Authorization": f"Bearer {token}"}, timeout=config.timeout_seconds)
        resp.raise_for_status()
        return resp.json()
    except httpx.HTTPError as exc:
        return {"error": f"LII gateway call failed: {exc}"}
