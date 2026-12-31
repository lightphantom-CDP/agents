# LII architecture

## Context

```
 Seller / analyst / officers ──► Frontend (nginx) ──► LII API (FastAPI) ◄── IR controller (separate process)
                                       │                  │   ▲                    │
 AWC Agent Studio agent ── tools ──────┘                  │   │ containment API     │ AWC adapter
   (4 tools, manifest-pinned)   POST /api/tools/{name}    │   └────────────────────┘  (verified or runbook)
                                                          │
                     Qdrant (VDR chunks) ◄────────────────┤
                     SQLite (state, ledger) ◄─────────────┤
                     Wazuh (JSON file / syslog) ◄─────────┤
                     MLflow + OTel (telemetry) ◄──────────┘
```

Trust boundaries:

1. **Agent to LII.** Every agent action goes through the tool gateway (`POST /api/tools/{name}`), which checks the
   session, deal assignment, tool allowlist, manifest hash and containment state before any data is returned.
2. **Seller to LII.** Seller uploads are inspected before they are indexed. Upload is the untrusted input that matters most.
3. **Controller to LII.** The controller authenticates with its own bearer token. It can only call containment and
   platform-action endpoints, not the business APIs.
4. **LII to Wazuh.** Outbound only. LII holds no Wazuh credentials.

## Components

| Package | Responsibility |
|---|---|
| `lii/business/` | Financial analytics, sessions, seller workflow (`vdr.py`), vector store with quarantine filter, PDF generators |
| `lii/agent/` | Tool gateway (`gateway.py`), reference agent (`runtime.py`), LLM clients: `SimulatedLLM` and `OpenAICompatibleLLM` |
| `lii/security/` | Detectors, MCP tool registry, correlator, continuous monitor |
| `lii/response/` | Containment service, recovery manager, regression suite |
| `lii/audit/` | Hash-chained ledger and NIST evidence mapping |
| `lii/siem/` | Wazuh forwarder with file and syslog transports and an outbox for retry |
| `lii/telemetry/` | Judge definitions, MLflow bridge, OpenTelemetry exporter |
| `lii/capabilities.py` | Register of AWC/CCF capabilities, their verification status and fallbacks |
| `ir-controller/` | Reconciliation loop: reads open incidents, applies the playbook, calls the AWC adapter |

## Detection pipeline

```
trace / upload / catalog snapshot / judge verdict
  → detectors (deterministic first, heuristics second, LLM Guard optional)
  → de-duplicated findings (fingerprint)
  → correlation (shared session, document, tool, or company)
  → incident only if: cross-family corroboration OR runtime session observation,
    and the risk score reaches the threshold (default 70)
  → SIEM event + audit ledger entry + MLflow assessment
```

Ingest-only findings (for example a hidden-text PDF before any agent reads it) go to the watchlist. They become an incident
when an agent run actually consumes the content. This reduces false positives from documents nobody reads.

## Containment model

The playbook (`ir-controller/lii_controller/playbooks.json`) maps finding categories to controls:

| Control | Effect at the LII gateway | AWC action |
|---|---|---|
| `quarantine_document` | Removed from retrieval and from every agent answer | none |
| `revoke_session` | All further tool calls for the session are denied, permanently | `admin_session_cancel`, `session_revocation` (manual until verified) |
| `disable_tool` | Tool calls are denied for every session | `mcp_containment_api` (manual until verified) |
| `taint_recommendation` | Draft recommendations are marked `tainted` so they are not relied on for the investment decision | none |
| `suspend_uploads` | The seller's uploads are blocked pending review | none |

Containment is **scoped**. In the reference scenario, the affected session and document stop, while other analysts on the
same company and other companies keep working. The demo runner checks this.

## Recovery

1. A security officer creates a plan naming replacement documents or tools.
2. Validation checks that quarantined vectors are purged, replacements are from the same company and differ from the
   quarantined file, pass inspection, have provenance-matched vector hashes, and that affected sessions stay revoked.
3. The regression gate runs adversarial cases against the agent.
4. A different security officer approves. Approving your own plan returns HTTP 403.

## Data

* `companies.json` holds the three synthetic targets and their financials. Financial figures in documents and answers are
  checked against these authoritative records.
* At ingest, the SHA-256 of each chunk's text is registered in SQLite. During recovery, the text of each stored vector is
  re-hashed and compared with that registration, so tampered or injected vectors are detected.

## Evidence and assurance

* The audit ledger is append-only and hash-chained. `GET /api/audit/verify` and `/readyz` report whether it is intact.
* `GET /api/audit/nist-report` returns evidence per outcome: the ledger action types and sample entry IDs behind each one.
* Wazuh rules 100100-100199 (`siem/wazuh/rules/lii_rules.xml`) turn LII events into alerts, from finding severity up to
  incident declaration, containment and recovery.

## Scaling and state

The API is a single writer (SQLite) and runs as one replica. The IR controller is stateless and can be restarted at any
time, because incident state lives in the API. The next step for scale-out is a Postgres backend behind the same
`lii/db.py` interface.
