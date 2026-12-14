# Leo Investment Intelligence (LII)

**NIST-aligned continuous AI security monitoring, detection, response and recovery** for an AI-assisted private equity
due diligence platform. LII is a reference architecture: the due diligence business logic is intentionally small
(about 20% of the work) so that the security lifecycle (about 80%) can be shown end to end.

The AI agent runs in **AWC Agent Studio 2.0**. LII observes and contains it through its tool gateway, the Qdrant
retrieval layer and MLflow traces, and feeds a customer-owned **Wazuh** SIEM.

| Area | What it covers |
|---|---|
| Business | Three synthetic targets, analyst workspace, seller portal (submit, KYC, approve, NDA, upload), Virtual Data Room |
| Detection | Hidden-text PDF inspection, prompt injection, RAG poisoning, MCP tool poisoning and drift, unauthorized decisions, numeric contradictions, exfiltration, behaviour anomalies |
| Correlation | Findings grouped into incidents with a 0 to 100 risk score; ingest-only findings stay on a watchlist until corroborated |
| Response | Independent IR controller; document quarantine, session revocation, tool disable, recommendation tainting, upload suspension; AWC actions with manual runbooks where the API is unverified |
| Recovery | Validated replacement documents and tools, regression gate, two-person approval (a different security officer must approve) |
| Assurance | Hash-chained audit ledger, Wazuh forwarding (JSON file and syslog), evidence mapping to 42 NIST AI RMF 1.0 and CSF 2.0 outcomes |

The NIST mapping is alignment evidence for an assessment. It is not a claim of NIST compliance.

## Repository layout

```
backend/            FastAPI service, detectors, containment, recovery, audit, SIEM forwarder, tests
ir-controller/      Independent incident response controller (own process, own service token)
agent-studio/       Agent definition, LLM judges, and the four Agent Studio tools (packaged by script)
frontend/           React + TypeScript dashboard (analyst, seller, security operations, audit)
siem/wazuh/         Wazuh decoders, rules (100100-100199) and sample events
deploy/helm/lii/    Helm chart for Kubernetes / Cloudera Cloud Factory
scripts/            End-to-end demo scenarios and Agent Studio tool packaging
docs/               Architecture and AWC capability verification
```

## Quick start (no AWC required)

The reference runtime uses a deterministic `SimulatedLLM` that obeys injected instructions, so every attack can be
reproduced without a model endpoint. Qdrant runs in memory and Wazuh events go to a local file.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements.txt pytest==8.3.4

# Automated tests (detectors, tools, correlation, containment, recovery, audit, Agent Studio manifests)
pytest backend/tests -q

# Full attack, containment and recovery scenarios, in process
python scripts/run_demo_scenarios.py
```

Run the API and the independent controller in two terminals:

```bash
cd backend && PYTHONPATH=.:../ir-controller uvicorn --factory lii.main:create_app --port 8000
cd backend && LII_CONTROLLER_TOKEN=dev-controller-token PYTHONPATH=.:../ir-controller python -m lii_controller
```

Then run the dashboard:

```bash
cd frontend && npm ci && npm run dev    # http://localhost:5173, proxies /api to localhost:8000
```

Sign in as a persona from the header selector. The identity headers stand in for the OIDC identity that the
ingress sets in CCF.

## Deployment

* **Docker Compose** (single host): copy `.env.example` to `.env`, replace the tokens, then `docker compose up --build`.
  The dashboard is on port 8080 and the API is bound to 127.0.0.1:8000.
* **Helm** (Kubernetes or CCF): `helm install lii deploy/helm/lii --set secrets.existingSecret=<secret>`. The secret must
  hold `LII_CONTROLLER_TOKEN` and `LII_TELEMETRY_TOKEN`. See `values.yaml` for ingress, Qdrant, LLM and persistence settings.

The API uses SQLite and must run as a single replica. Qdrant and the LLM endpoint are external dependencies in production.

## Connecting AWC Agent Studio

1. Package the tools: `python3 scripts/package_agent_studio_tools.py` writes `agent-studio/dist/*.zip`.
2. Create the agent from `agent-studio/agent_definition.md`, upload the four tools, and set the LII API URL and tool token.
3. Create the five LLM judges from `agent-studio/judges.json`.
4. Point LII at the AWC inference endpoint with `LII_LLM_BASE_URL`, `LII_LLM_MODEL` and `LII_LLM_API_KEY`.
5. Work through `docs/CAPABILITY-VERIFICATION.md` before relying on any automated AWC containment action.

Until the steps in the capability checklist are verified, LII records the AWC actions as `manual_required` with a runbook.

## Known limitations

* The simulated LLM and hashing embedder are for reproducible testing. Real model behaviour will differ, and detectors
  must be re-tuned against it.
* Identity is taken from `X-LII-User` / `X-LII-Role` headers. Production requires the ingress to authenticate users
  and strip these headers from client requests.
* KYC is simulated (format and evidence checks only).
* AWC administrative actions (session cancel, session revocation, MCP disable) are not automated until verified.
* Not yet built: PyRIT and garak regression campaign configurations.
* The dashboard is plain CSS. It has no automated browser test suite. It was checked against the live API in a headless browser.
* In this build environment no Docker daemon was available, so the Dockerfiles and compose file were checked for file
  layout and YAML validity but not built or run. The Helm chart was linted and rendered, not installed on a cluster.
* The MCP tool catalog in `backend/lii/platform.py` includes a deliberately poisoned export tool for demonstrations.
