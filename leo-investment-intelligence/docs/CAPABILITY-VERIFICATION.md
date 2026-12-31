# AWC / CCF capability verification

LII depends on several platform capabilities that are not all confirmed as available programmatically. Each one has a
fallback, so the reference build works without it. Use this checklist when AWC Agent Studio is configured to decide
which capabilities to enable.

The register lives in `backend/lii/capabilities.py`. Override a status per environment:

```bash
LII_CAP_ADMIN_SESSION_CANCEL=verified   # or unavailable
```

`GET /api/security/capabilities` reports the effective status. The dashboard reads the same endpoint.

## Procedure

For each capability:

1. Confirm it on the AWC or CCF environment with the check listed below. Record the evidence (screenshot or API response) in your assessment file.
2. Set the matching `LII_CAP_*` variable to `verified`, or leave it as `pending`.
3. For automated actions, also set `AWC_VERIFIED_CAPABILITIES` and `AWC_ENDPOINT_<CAPABILITY>` (see below). The IR controller
   executes an action only when both are set. Otherwise it records `manual_required` with a runbook.
4. Re-run `scripts/run_demo_scenarios.py` against the environment with `--api-url`, and check that the platform action for each capability has the expected status.

## Capability checklist

| Key | Capability | Check in AWC / CCF | Fallback until verified |
|---|---|---|---|
| `agent_studio_ui` | Create and configure agents | Create `lii-due-diligence-analyst` from `agent-studio/agent_definition.md` | n/a (verified) |
| `mlflow_ui` | Native MLflow tracing UI | Open a trace from an agent run | n/a (verified) |
| `llm_judge_ui` | Native LLM judge interface | Create the five judges from `judges.json` | n/a (verified) |
| `ccf_access` | Cloudera Cloud Factory access | Log in to the CCF tenant and confirm the project | Run the Helm chart on any conformant Kubernetes cluster |
| `ccf_custom_helm` | Custom Helm app on CCF | Deploy `deploy/helm/lii` to a CCF namespace | Deploy to an external Kubernetes cluster with a network path to AWC |
| `awc_inference_endpoint` | OpenAI-compatible inference endpoint | `curl $LII_LLM_BASE_URL/models` with the key returns the model; test an answer from the reference agent | `SimulatedLLM` (reference runtime only) |
| `agent_studio_api` | Programmatic access to Agent Studio | Call the Agent Studio REST API with a service token and list agents | Tools call the LII gateway; the tool catalog is exported manually and scanned with `POST /api/security/catalog/scan` |
| `mlflow_api` | Programmatic MLflow (search traces, log feedback) | `mlflow.search_traces` and `log_feedback` succeed with the LII token | Gateway telemetry is evaluated directly; assessments kept in LII |
| `continuous_evaluation` | Scheduled judges on new traces | A judge runs automatically on a new trace without manual action | LII evaluates every gateway call; `POST /api/telemetry/mlflow/poll` for pulls |
| `admin_session_cancel` | Cancel a running Agent Studio session | Cancel a test session from the API and confirm it stops | Gateway denies all tool calls for the session, and a runbook is recorded |
| `session_revocation` | Permanent session revocation | Revoke a test session and confirm it cannot resume | Gateway never re-admits the session ID |
| `mcp_containment_api` | Programmatic MCP tool disable | Disable a test tool and confirm the workflow cannot call it | Gateway blocks the tool; runbook for removal and redeploy |
| `deployment_switching` | Switch to a validated workflow version | Redeploy the previous workflow version via API or UI | Recovery plan plus manual redeploy |
| `telemetry_export` | Export telemetry and audit from AWC | Confirm AWC exports traces or audit logs to an external collector | LII forwards its own events to Wazuh and exports OTel |

## Enabling automated AWC actions

Set these on the IR controller's deployment. Do not set them on the API.

```bash
AWC_BASE_URL=https://awc.example.internal
AWC_API_TOKEN=<service token from the secret store>
AWC_VERIFIED_CAPABILITIES=admin_session_cancel,mcp_containment_api
AWC_ENDPOINT_ADMIN_SESSION_CANCEL="POST /api/v2/sessions/{target}/cancel"
AWC_ENDPOINT_MCP_CONTAINMENT_API="POST /api/v2/tools/{target}/disable"
```

The endpoint paths above are examples. Use the paths you verified in your environment. A capability listed in
`AWC_VERIFIED_CAPABILITIES` without an endpoint template still returns `manual_required`.

## Evidence to keep

For each capability: the date, the environment, the check performed, the response or screenshot, and the name of the person
who verified it. Store this with the NIST evidence for the assessment.
