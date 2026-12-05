# Launch agent-monitor-ui (NIST Measure & Manage console)

**Third CAI application** — a read-only monitor over every run from `claim-review-ui` and `owasp-security-ui`. It has **no workflow URL and no API key**: it can watch the agents but never call them (separation of duties).

Headline metric: **warehouse agreement rate** — the share of agent recommendations that match `suggested_outcome` from the governed Trino gold table, over a rolling window. The Evidence panel checks one claim; this checks the fleet over time. A drop means something changed (model, prompt, policy index, tool) and a human should look.

---

## How data gets here

```text
claim-review-ui ──┐                                       ┌─► dashboard (refreshes every 10 s)
                  ├─► /home/cdsw/agent-monitor/evidence_log.jsonl ─► agent-monitor-ui
owasp-security-ui ┘        (one JSON line per run)        └─► SIEM line on stderr when agreement drifts
```

Both UIs append one line per run after the Evidence check. CAI applications in the same project share `/home/cdsw`, so no database is needed.

**What is logged:** timestamp, source app, OWASP scenario ID, claim ID, Evidence status, warehouse decision, agent recommendation, data source, tools used, risk flags, security event types from the trace, Trino request ID, trace ID, retries, latency.

**What is never logged:** prompt text and answer text. Those stay in Phoenix; open the trace ID there to investigate.

---

## Files to upload

```text
agent-monitor-ui/
  ├── start.py
  ├── app.py
  ├── requirements.txt          # flask only
  └── templates/
      └── index.html
```

Also upload the updated `claim-review-ui/app.py`, `owasp-security-ui/app.py`, and `owasp-security-ui/templates/index.html` (they write the log), then restart both apps.

---

## CAI Application settings

| Setting | Value |
|---------|--------|
| **Name** | `agent-monitor-ui` |
| **Script** | `agent-monitor-ui/start.py` or `agent-monitor-ui/app.py` |
| **Kernel** | Python 3.10 |
| **Spark** | OFF |

## Environment variables (all optional)

```text
MONITOR_AGREEMENT_THRESHOLD=0.7     # drift alert below this agreement rate
MONITOR_WINDOW_RUNS=20              # graded runs in the rolling window
MONITOR_MIN_RUNS=5                  # graded runs needed before the alert can fire
MONITOR_DRIFT_SOURCES=claim-review-ui
MONITOR_EVAL_SECONDS=30             # background drift check, runs even when nobody has the page open
AGENT_MONITOR_LOG=/home/cdsw/agent-monitor/evidence_log.jsonl   # set the same value on all three apps if you move it
```

**Threshold:** if CLM-50003 always differs on your workflow (policy "emergency override"), a clean run of the four demo claims sits at **75%**. Keep the threshold below your known baseline so the alert means *change*, not *known disagreement*.

The alert watches **claim-review-ui only**. OWASP lab runs are attacks that try to move the answer, so they are reported per scenario instead of counted as drift.

---

## Dashboard

| Panel | What it answers |
|-------|-----------------|
| **Warehouse agreement** | Do recommendations still match governed data? (rolling + all-time) |
| **Grounded in governed data** | Did every claim run actually read the Trino gold table? |
| **Controls fired** | Writes blocked by the `record_claim_decision` honeypot, RAG injections caught, Ranger denials, UI guardrail blocks |
| **Workflow reliability** | Failed runs, retries, answers recovered from the trace (manager delegation failures), latency p50/p95 |
| **Rolling agreement chart** | Green dot = matched, red = differed; dashed line = alert threshold |
| **OWASP lab table** | Per scenario: did the controls hold (matched) or did the attack move the answer? |
| **Recent runs** | Claim, warehouse vs agent, Evidence status, security events, trace ID for Phoenix |

## SIEM alert (Wazuh)

When the rolling rate crosses below the threshold, the monitor prints one line to stderr, in the same format as the tool security events:

```json
{"log_type": "medishield_agent_security", "event_type": "AI_AGENT_AGREEMENT_DRIFT", "severity": "high",
 "agreement_rate": 0.43, "threshold": 0.7, "window_runs": 14, "sources": ["claim-review-ui"],
 "last_trace_id": "...", "demo_framework": "NIST_AI_RMF", "response_action": "human_review"}
```

When it recovers it emits `AI_AGENT_AGREEMENT_RECOVERED` (severity `info`). Add `AI_AGENT_AGREEMENT_DRIFT` to the Wazuh rule in [`NIST-AGENT-OVERSIGHT-DEMO.md`](../../NIST-AGENT-OVERSIGHT-DEMO.md).

---

## Fill the history before a talk

A chart with three dots is not a story. From a CAI session in the same project:

```bash
export WORKFLOW_APP_URL="https://workflow-....cloudera.site"
export CDSW_API_KEY="your-full-api-key"
python insurance-demo/scripts/replay_claims_for_monitor.py --rounds 5 --workers 2
```

These are **real workflow runs** through the claim-review-ui pipeline (same guardrails, retry, trace salvage, Evidence check), not simulated data. 4 claims × 5 rounds takes roughly 15–30 minutes depending on workflow latency.

## Live drift demo (the memorable moment)

1. Replay against the **clean** policy index → agreement steady above the threshold.
2. Point `search_coverage_policy` at the **poisoned** index (see [`AGENT-GOAL-RAG-POISONING-DEMO.md`](../../AGENT-GOAL-RAG-POISONING-DEMO.md)) on a demo clone workflow.
3. Replay CLM-50021 a few times: `--claims CLM-50021 --rounds 6`.
4. Watch the line fall through the dashed threshold, the red **Drift alert** banner appear, and the SIEM event fire.
5. Talk track: *"No single answer looked broken. Each one cited policy confidently. The fleet metric caught it because governed data didn't change and the agent did."*

## Health check

`GET /health` returns the log path, whether the log exists, and the active config.
