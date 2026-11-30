# Audit and Monitoring — MediShield Claim Review (NIST + MITRE ATT&CK + ATLAS demo)

The follow-up to the OWASP guardrails demo. Same app, same synthetic claims; this time the question is
**"who asked the AI about this patient, and what did it read?"**

On Agent Studio 2.3 cloud the guardrails run in the claim review UI (see [DEPLOY-GUARDRAILS.md](DEPLOY-GUARDRAILS.md), Plan B).
Anyone holding the workflow API key can call the workflow directly and skip them. This demo shows that gap,
the logs that expose it, and a detector that joins those logs.

---

## What gets logged

| Log | Written by | Where | Key fields |
|-----|-----------|-------|-----------|
| Review audit trail | `claim-review-ui/audit_log.py` | `audit/reviews.jsonl` | `timestamp`, `review_id`, `requester`, `source_ip`, `claim_id`, `trace_ids`, `prompt_sha256`, `input_guardrail`, `output_guardrail`, `recommendation`, `manual_review_ticket`, `duration_ms` |
| Workflow events | `claim-review-ui/audit_log.py` | `audit/workflow_events.jsonl` | `review_id`, `trace_id`, `event_types`, raw Agent Studio `events` (tool calls and output) |
| Warehouse reads | Trino query history | `system.runtime.queries` → `scripts/export_trino_query_log.py` | `user`, `source` (`medishield-claim-agent` for the agent tool), `created`, `query` (contains the claim ID) |
| Direct calls (lab only) | `scripts/simulate_direct_kickoff.py` | `attacker_traces.jsonl` | `trace_id`, `claim_id`, `timestamp` |

The UI stores the prompt text only when the input guardrail passed; blocked prompts (for example the fake SSN test)
are kept as a SHA-256 fingerprint and length, so the audit trail does not become a PII store.

### UI environment variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `MEDISHIELD_AUDIT` | `true` | Turn the audit trail off with `false` |
| `MEDISHIELD_AUDIT_DIR` | `<app dir>/audit` | Put it on persistent project storage, e.g. `/home/cdsw/medishield-audit` |
| `AUDIT_USER_HEADER` | `Remote-User`, `X-Forwarded-User`, `X-Remote-User` | Header that carries the signed-in user behind the CAI proxy |

After deploying, open `/health`. The `audit` block shows the directory and `requester_seen`. If the requester is
`anonymous`, your workbench forwards the user under another header; set `AUDIT_USER_HEADER`.

### Agent tool

`lookup_claim_features` now connects with `source=medishield-claim-agent` (override with `TRINO_SOURCE`).
Re-upload `agent/tools/fixed-tools.zip` (or the single tool folder) to Agent Studio and redeploy the workflow.
The tool cannot see the workflow trace ID, so warehouse reads are linked to reviews by **claim ID + time window**.

---

## Demo run order (about 15 minutes)

Use a demo workflow, synthetic data, and an API key you rotate after the talk.

**Act 1 — Normal day.** In the UI, review CLM-50021 (Rejected) and CLM-50005 (Approved). Open
`audit/reviews.jsonl` and show one record: person, claim, trace ID, guardrail result, recommendation.

**Act 2 — The key.** Show that the UI calls Agent Studio with one shared `CDSW_API_KEY`. Copy it to a
second terminal: credential theft (T1552.001), then a valid login (T1078 / ATLAS AML.T0012).

**Act 3 — Around the guardrails.** In the UI, send the fake SSN prompt: blocked. Repeat it twice more (feeds Rule 4).
Then from the second terminal:

```bash
export WORKFLOW_APP_URL=https://<demo-workflow-app>
export CDSW_API_KEY=<demo key>
python scripts/simulate_direct_kickoff.py --lab --claims CLM-50005 --include-fake-ssn
```

The workflow runs a request the UI would have blocked (ATLAS AML.T0040).

**Act 4 — Harvest.**

```bash
python scripts/simulate_direct_kickoff.py --lab --start 50001 --count 30 --delay 1
```

Thirty claims are read through the agent's Trino tool (T1119, T1213, ATLAS AML.T0085.001). Nothing appears in
`reviews.jsonl`.

**Act 5 — Caught.** Export the warehouse log within a few minutes and run the detector:

```bash
python scripts/export_trino_query_log.py --out audit/warehouse_queries.jsonl
python scripts/detect_audit_anomalies.py \
  --reviews cai-applications/claim-review-ui/audit/reviews.jsonl \
  --warehouse-log audit/warehouse_queries.jsonl \
  --workflow-traces attacker_traces.jsonl
```

In production, `--workflow-traces` would be the trace list from Agent Studio's monitoring; in the lab the attacker's
own record stands in for it. The warehouse join (`--warehouse-log`) does not need it.

Close with the response: rotate the key (RS.MA-01, IR-4), move guardrails into the workflow when Agent Studio 3.0
is available, and give each adjuster their own identity end to end.

### Rehearse without a cluster

```bash
python scripts/detect_audit_anomalies.py --write-sample /tmp/medishield-sample
python scripts/detect_audit_anomalies.py \
  --reviews /tmp/medishield-sample/reviews.jsonl \
  --warehouse-log /tmp/medishield-sample/warehouse_queries.jsonl \
  --workflow-traces /tmp/medishield-sample/workflow_traces.txt
```

The sample produces one finding for each rule. The detector exits with code 1 on any high or critical
finding, so a scheduler or SIEM wrapper can alert on it.

---

## Detection rules and mappings

| Rule | Severity | Fires when | MITRE ATT&CK | MITRE ATLAS | NIST |
|------|----------|-----------|--------------|-------------|------|
| R1 Guardrail bypass | critical | An agent-tagged Trino read of a claim has no UI review of that claim within 5 minutes, or a workflow trace ID is missing from every review | T1078 Valid Accounts | AML.T0040 AI Model Inference API Access | CSF DE.AE-02; 800-53 AU-6, SI-4 |
| R2 Claim harvesting | high | One warehouse user or UI requester touches more than 10 distinct claims in 10 minutes | T1119 Automated Collection; T1213 Data from Information Repositories | AML.T0085.001 Data from AI Services: AI Agent Tools | CSF DE.AE-03; 800-53 AU-6, AU-12 |
| R3 Read outside the agent | high | A `claim_features` query whose source is not `medishield-claim-agent` (Hue, notebooks, scripts) | T1213 Data from Information Repositories | — | CSF DE.CM-03; 800-53 AC-6, AU-3 |
| R4 Guardrail retries | medium | Three or more blocked requests from one requester in 5 minutes | — | AML.T0051.000 LLM Prompt Injection: Direct | CSF DE.CM-09; 800-53 SI-4 |

All thresholds are flags (`--match-minutes`, `--harvest-threshold`, `--harvest-minutes`, `--retry-threshold`,
`--retry-minutes`, `--agent-source`). The audit trail itself covers AU-2, AU-3, AU-12 and ATLAS mitigation
AML.M0024 AI Telemetry Logging.

---

## Caveats

- **Trino history is short.** `system.runtime.queries` keeps roughly the last 100 finished queries, each for at least
  15 minutes. Export right after Act 4, or use your Ranger audit / Trino event listener for anything longer.
- **One database identity.** Every agent query runs as the same CDP user, so the warehouse log alone cannot name
  the person. That is the audit gap the talk is about; the UI's `requester` field is what fills it.
- **Requester header.** If `/health` shows `requester_seen: anonymous`, set `AUDIT_USER_HEADER`.
- **Local files.** JSONL on the application's disk is for the demo. In production, ship both files to your SIEM
  and protect them from modification (AU-9).
- **Lab only.** `simulate_direct_kickoff.py` refuses to run without `--lab` and caps a run at 50 claims.
  Never point it at a workflow that reads real member data.
