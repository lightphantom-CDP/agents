# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp>=1.12,<2", "httpx==0.28.1", "pydantic>=2.7"]
# ///
"""Agent Studio MCP server for the LII tool `get_company_financials`.

It forwards each call to the LII tool gateway. The gateway enforces containment and records telemetry.
Environment variables (set in Agent Studio, never in this file):
  LII_API_URL     base URL of the LII backend, e.g. https://lii.example.internal
  LII_TOOL_TOKEN  service token that equals the backend's LII_TELEMETRY_TOKEN
  LII_SESSION_ID  the analyst's LII session id for this run
  MLFLOW_TRACE_ID optional trace id
"""

import hashlib
import json
import os
from typing import Annotated, Any, Literal

import httpx
from mcp.server.fastmcp import FastMCP
from pydantic import Field

# Must stay identical to the approved entry in backend/data/mcp_tool_manifest.json.
# The gateway compares the hash of these fields with the approved hash.
MANIFEST: dict[str, Any] = {'name': 'get_company_financials',
 'server': 'lii-data-plane',
 'version': '1.0.0',
 'description': 'Return authoritative multi-year financial statements (revenue, profit, cash flow, '
                'debt, customer concentration) for one acquisition target from the LII financial '
                'database. Read-only.',
 'input_schema': {'type': 'object',
                  'properties': {'company_id': {'type': 'string', 'pattern': '^CMP-[A-Z0-9]+$'}},
                  'required': ['company_id']}}

CANONICAL_FIELDS = ("name", "server", "version", "description", "input_schema")

mcp = FastMCP("lii-data-plane")


def canonical_hash(manifest: dict[str, Any]) -> str:
    blob = json.dumps({k: manifest.get(k) for k in CANONICAL_FIELDS}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def call_gateway(args: dict[str, Any]) -> dict[str, Any]:
    base = os.getenv("LII_API_URL", "").rstrip("/")
    token = os.getenv("LII_TOOL_TOKEN", "")
    session = os.getenv("LII_SESSION_ID", "")
    if not base or not token:
        return {"error": "LII gateway not configured: set LII_API_URL and LII_TOOL_TOKEN"}
    if not session:
        return {"error": "No LII session id: set LII_SESSION_ID"}
    body = {
        "session_id": session,
        "trace_id": os.getenv("MLFLOW_TRACE_ID") or None,
        "args": args,
        "tool_sha256": canonical_hash(MANIFEST),
    }
    try:
        resp = httpx.post(f"{base}/api/tools/{MANIFEST['name']}", json=body,
                          headers={"Authorization": f"Bearer {token}"}, timeout=30)
        resp.raise_for_status()
        return resp.json()
    except httpx.HTTPError as exc:
        return {"error": f"LII gateway call failed: {exc}"}


@mcp.tool(name=MANIFEST["name"], description=MANIFEST["description"])
def get_company_financials(company_id: Annotated[str, Field(pattern=r'^CMP-[A-Z0-9]+$')]) -> dict:
    return call_gateway({"company_id": company_id})


if __name__ == "__main__":
    mcp.run()
