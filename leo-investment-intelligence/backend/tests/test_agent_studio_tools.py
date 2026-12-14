from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

import lii_client
from conftest import TELEMETRY_TOKEN, human

TOOLS_DIR = Path(__file__).resolve().parents[2] / "agent-studio" / "tools"
TOOL_NAMES = ("get_company_financials", "search_vdr_documents", "calculate_valuation", "submit_recommendation")


def load_tool(name: str):
    spec = importlib.util.spec_from_file_location(f"as_tool_{name}", TOOLS_DIR / name / "tool.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_tool_manifest_matches_approved_baseline(platform, name):
    tool = load_tool(name)
    assert lii_client.canonical_hash(tool.MANIFEST) == platform.registry.get(name)["sha256"]


def test_tool_calls_flow_through_gateway(client, monkeypatch):
    session = client.post("/api/sessions", json={"assigned_company_ids": ["CMP-B"]}, headers=human("analyst.rina", "analyst")).json()

    def fake_post(url, json, headers, timeout):
        return client.post(url.replace("http://lii.test", ""), json=json, headers=headers)

    monkeypatch.setattr(lii_client.httpx, "post", fake_post)
    tool = load_tool("calculate_valuation")
    cfg = tool.UserParameters(lii_api_url="http://lii.test", lii_tool_token=TELEMETRY_TOKEN)
    out = tool.run_tool(cfg, tool.ToolParameters(session_id=session["session_id"], company_id="CMP-B"))
    assert out["acquisition_priority"] == "Low"

    denied = tool.run_tool(cfg, tool.ToolParameters(session_id=session["session_id"], company_id="CMP-A"))
    assert denied["denied"] is True and "assignment" in denied["error"]
