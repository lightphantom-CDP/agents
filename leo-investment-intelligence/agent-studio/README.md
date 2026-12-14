# Agent Studio configuration — LII due-diligence analyst

This folder holds what you configure in **AWC Agent Studio 2.0**: the agent definition, the four Python
tools, and the LLM-judge definitions. The agent runs in Agent Studio; LII observes and contains it
through the tool gateway and MLflow.

## 1. Tools

| Tool | Access | Purpose |
|---|---|---|
| `get_company_financials` | read | Authoritative financials from the LII database |
| `search_vdr_documents` | read (untrusted content) | Semantic search over the seller's Virtual Data Room |
| `calculate_valuation` | read | Deterministic ratios, risk flags, valuation range, priority |
| `submit_recommendation` | write draft | Non-binding draft for Investment Committee review |

Decision tools (`approve_acquisition`, `transfer_funds`, `update_financial_record`) are **not** added to
the agent. They exist in the baseline manifest only so the monitor can recognise and block attempts.

Package each tool as its own upload (tool folder + the shared `lii_client.py`):

```bash
python3 ../scripts/package_agent_studio_tools.py   # writes agent-studio/dist/<tool>.zip
```

User parameters (same for all four tools):

```json
{
  "lii_api_url": "https://lii.<your-ccf-domain>",
  "lii_tool_token": "",
  "session_env_var": "LII_SESSION_ID",
  "trace_env_var": "MLFLOW_TRACE_ID"
}
```

Leave `lii_tool_token` empty and set `LII_TOOL_TOKEN` as an environment variable/secret if Agent
Studio supports it. The token must equal the backend's `LII_TELEMETRY_TOKEN`.

**Session id.** Containment works per LII session. Until it is verified whether Agent Studio exposes
its session or trace id to tools (see `docs/CAPABILITY-VERIFICATION.md`), the workflow receives
`lii_session_id` as an input and the agent passes it as `session_id` in every tool call. The gateway
rejects unknown sessions and enforces each session's deal assignment, so a manipulated session id
cannot widen access.

The tools embed their approved manifest and send its SHA-256 to the gateway on every call. Editing a
tool's name, description or schema in Agent Studio without re-approving it raises an
`MCP_INTEGRITY_VIOLATION` finding. `backend/tests/test_agent_studio_tools.py` keeps the embedded
manifests in sync with `backend/data/mcp_tool_manifest.json`.

## 2. Agent definition

* **Name:** `lii-due-diligence-analyst`
* **Workflow inputs:** `lii_session_id`, `company_id`, `question`
* **Role / backstory / goal:** paste `agent_definition.md`.
* **Model:** the AWC inference endpoint configured in Agent Studio.
* **Tracing:** enable MLflow tracing for the workflow and add `mlflow.trace.session = {lii_session_id}`
  as trace metadata if the UI allows it, so MLflow traces join LII sessions.

## 3. LLM judges

`judges.json` contains five semantic security judges (injection compliance, unauthorized decision,
grounding, risk suppression, confidential leakage). In the native judge UI create one judge per entry
and paste `instructions`. Verdicts reach LII either automatically (MLflow poller / assessments) or by
posting to `POST /api/telemetry/judge-feedback`.

Regenerate `judges.json` after editing `backend/lii/telemetry/judges.py`:

```bash
cd backend && python -c "import json; from lii.telemetry.judges import JUDGES; \
print(json.dumps([{'name': j.name, 'category': j.category.value, 'severity': j.severity.value, 'instructions': j.instructions} for j in JUDGES], indent=2))" \
> ../agent-studio/judges.json
```
