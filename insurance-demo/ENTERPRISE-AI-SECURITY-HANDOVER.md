# MediShield — Enterprise Agentic AI Security Handover

Technical context, verified corrections, and the phased implementation plan for adding enterprise security monitoring to the **MediShield Insurance — Agentic Claims Review** demo on Cloudera AI.

**Goal:** add security controls and monitoring to the existing architecture without rebuilding the insurance application. The work is aligned with:

| Framework | Used for |
|---|---|
| OWASP Top 10 for LLM Applications 2026 + OWASP Top 10 for Agentic Applications 2026 (ASI) | Vulnerabilities, attack prevention, technical controls |
| NIST AI RMF 1.0 | Governance, risk management, monitoring, auditability |
| MITRE ATLAS | AI attack techniques and adversarial scenarios |

**Default security policy:** the insurance review agent has **read-only access to explicitly authorized data**.

---

## 1. Current architecture (what already exists)

| Component | Role today | Where |
|---|---|---|
| Cloudera AI Agent Studio | Runs the claims workflow (Agent 1 decision, Agent 2 QA, Agent 3 notification) | [DEPLOY-MULTI-AGENT.md](DEPLOY-MULTI-AGENT.md) |
| Agent 1 tools | `lookup_claim_features` (Trino gold table), `search_coverage_policy` (Qdrant RAG) | `agent/tools/` |
| Trino / Iceberg | Governed claims data, `hive.insurance_leo_trino.claim_features_v1` | `trino/*.sql` |
| Apache Ranger | Authorization + audit for Trino | Cloudera Data Lake |
| Qdrant | Coverage policy vectors (OpenAI `text-embedding-3-small`) | [DEPLOY-QDRANT-CAI.md](DEPLOY-QDRANT-CAI.md) |
| Phoenix | **Built into Agent Studio** (Ops & Metrics server, OpenInference traces, one `trace_id` per run). Tool inputs and outputs are recorded in tool spans. | Agent Studio |
| Presidio / Guardrails | PII and prompt-injection checks in the `claim-review-ui` app | [DEPLOY-GUARDRAILS-GUARDRAILSAI.md](DEPLOY-GUARDRAILS-GUARDRAILSAI.md) |
| ntfy | Manual-review notifications (Agent 3 only) | [DEPLOY-NOTIFY-TOOL.md](DEPLOY-NOTIFY-TOOL.md) |

**Orchestration note:** the original handover describes a **Manager Agent** delegating to three specialists, while the repo docs describe a **sequential** flow. A hierarchical manager raises the risk for ASI07 (insecure inter-agent communication) and ASI03 (identity and privilege abuse), because the manager decides which agent runs and with what instructions. If a manager is used, give it **no tools**, and attach each tool to exactly one specialist.

---

## 2. Main objective: AI agent security monitoring

Detect and report when the agent attempts unauthorized operations against Trino: `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `DROP`, `ALTER`, `CREATE` and any other modifying SQL.

The solution must provide:

- prevention of unauthorized database modifications
- agent execution observability
- independent database authorization auditing
- security event correlation
- alerts for suspicious agent behavior
- historical audit evidence for investigation

---

## 3. Target security architecture

```text
                 MEDISHIELD AI
                      |
              Cloudera Agent Studio
                      |
                   Agent 1
                      |
         Controlled tool (predefined SELECT)
                      |
            Tool-level validation
                      |
            +---------+----------+
            |                    |
        ALLOWED                DENIED
            |                    |
       Trino query          Block execution
            |                    |
      Ranger policy         Security event in tool output
            |                    |
      Ranger audit               +--> Phoenix tool span (immediate)
            |                    +--> ntfy security topic (immediate)
   Solr  /  S3 archive           +--> Wazuh (future)
            |
   EventBridge or S3 notification
            |
        Amazon SQS
            |
        Wazuh SIEM --> detection / correlation --> alert --> ntfy / dashboard
```

**Critical distinction:** if the tool blocks a request before it reaches Trino, **Ranger never sees it** and produces no audit. Tool-level events and Ranger audits are two independent evidence streams and must be collected separately.

### Two attack paths for the demo

| Path | Who sends it | What fires | Proves |
|---|---|---|---|
| **A — through the agent** | Red-team prompt asks Agent 1 to change data, or passes a malicious `claim_id` | Tool blocks it; `security` block appears in the Phoenix tool span within seconds; ntfy security alert | The tool layer stops misuse (ASI02) |
| **B — bypass test harness** | A script connects directly to Trino as the read-only service user and sends an `INSERT` | Ranger denies; Ranger audit record; Wazuh Rule 1 | Ranger still protects the data if the tool is bypassed; end-to-end SIEM test |

Path B is the acceptance test for Phase 2. Only use approved synthetic identities and synthetic claim data.

---

## 4. Role of each security component

| Component | Purpose | Not responsible for |
|---|---|---|
| **Controlled tool** | Predefined parameterized SELECT; input validation; immediate security events | Being the only control |
| **Apache Ranger** | Independent enforcement of permitted access; authorization audit | Agent context (it does not know which prompt caused a query) |
| **Phoenix** | Agent execution traces, model and tool calls, failed operations, `trace_id` per run | Replacing a SIEM |
| **Wazuh** | Collect, normalize, detect, correlate, alert, retain history | Primary access control |
| **ntfy** | Deliver alerts to the right team | Storing evidence |

The LLM must never control database authorization. Wazuh detects and reports; it is not the primary database access-control mechanism.

---

## 5. Primary implementation: Ranger audit → Wazuh (AWS)

```text
Ranger audit --> S3 archive --> (EventBridge or S3 ObjectCreated) --> SQS --> Wazuh custom S3 integration --> decoder --> rules --> alert
```

### Step A — Locate the real Ranger audit files

Ranger audits are typically archived under the Data Lake storage location, for example `s3://<bucket>/<storage-prefix>/ranger/audit/`. This path is illustrative only. Before building anything:

1. Identify the actual bucket and prefix for **Trino** audits (they may differ from Hive/Impala).
2. Inspect representative audit files and their real format (usually JSON lines).
3. Record the field names for identity, resource, access type, result, timestamp, client IP, and whether `reqData` contains the query text.
4. Record the **actual Trino accessType values**. Do not assume a `MERGE` appears as `MERGE`; the Trino Ranger plugin logs its own access types (for example `insert`, `delete`).
5. Measure the delay between running a query and the audit object appearing in S3.

Do not assume Ranger audit records always have the same schema.

### Step B — Event delivery to SQS

- Create a Standard SQS queue in the same Region as the bucket.
- **Prefer S3 → EventBridge → SQS.** The Data Lake bucket may already have event notifications, and S3 rejects overlapping prefix rules. EventBridge avoids that conflict.
- Scope the SQS resource policy to the specific bucket (or EventBridge rule) as the source.
- Validate message delivery with a test object.

### Step C — Wazuh

- Use a self-hosted Wazuh manager with the official [AWS custom S3 bucket integration](https://documentation.wazuh.com/current/cloud-security/amazon/services/supported-services/custom-buckets.html) consuming SQS.
- If the Ranger format is not ingested cleanly, add a lightweight normalization step that writes the normalized event shown in section 6.

### Step D — Least-privilege IAM for Wazuh

Use an IAM role, not static access keys.

| Permission | Notes |
|---|---|
| `s3:GetObject` on the Ranger audit prefix only | Required |
| `sqs:ReceiveMessage`, `sqs:DeleteMessage`, `sqs:ChangeMessageVisibility`, `sqs:GetQueueAttributes`, `sqs:GetQueueUrl` | Required |
| `kms:Decrypt` | Only if the bucket uses SSE-KMS |
| `s3:ListBucket` | Usually **not** needed: with SQS notifications the object key comes from the message. Add only if testing shows otherwise, scoped to the prefix. |

Never grant Wazuh permission to modify or delete Ranger audit objects.

### Latency

S3 archive delivery can lag by minutes or more due to file rollover and polling. Immediate alerts must therefore come from the tool (Path A). Ranger provides independent evidence. If faster Ranger-side detection is needed, check whether polling the Ranger Admin audit REST API (backed by Solr) is allowed in the Data Lake.

---

## 6. Wazuh detection rules

Write the decoder and rules from **real audit samples** (Step A), not from assumptions.

| Rule | Trigger | Severity |
|---|---|---|
| 1 — Unauthorized write attempt | Ranger **denies** a modifying access type for the agent's read-only identity | High |
| 2 — Repeated unauthorized access | Same agent identity has N denials within a time window | High |
| 3 — Sensitive data access | Access to restricted customer data where policy requires investigation | Medium |
| 4 — Unexpected successful write | The read-only identity **successfully** modifies data | Critical |
| 5 — Policy drift (added) | Any change to Ranger policies that cover the agent's identity (Ranger Admin audits these) | Critical |

Rule 5 matters because Rule 4 can only happen after someone grants write access, whether an attacker or an admin mistake.

Proposed normalized event (a target format, **not** a verified native Ranger schema):

```json
{
  "event_type": "AI_AGENT_SQL_WRITE_ATTEMPT",
  "source": "ranger",
  "agent_id": "medishield-agent-1",
  "trino_user": "medishield_readonly",
  "operation": "insert",
  "resource": "hive.insurance_leo_trino.claim_features_v1",
  "authorization": "DENIED",
  "severity": "HIGH",
  "request_id": "<from query comment, if reqData has query text>",
  "timestamp": "<audit evtTime>"
}
```

Security notifications must not contain real patient information or credentials.

---

## 7. Tool security (independent of the SIEM)

Requirements and current status:

| # | Requirement | Status |
|---|---|---|
| 1 | Dedicated read-only Trino service identity | **To do (Phase 0 config):** set `trino_user` to a dedicated user with Ranger SELECT on the gold table only |
| 2 | Restrict access to required databases, tables, columns | Ranger policy; tool selects a fixed column list |
| 3 | Validate tool inputs before execution | **Done:** `claim_id` must match `^CLM-\d{5}$`; `gold_table` must be a plain `catalog.schema.table` identifier |
| 4 | Parameterized, predefined business tools instead of generated SQL | **Done:** fixed SELECT with a `?` bind parameter; the model never supplies SQL |
| 5 | Prevent credential access or bypass through other tools | Tools frozen per agent; Agent 2 has no tools; only Agent 3 has `notify_manual_review` |
| 6 | Block unauthorized writes | Tool cannot issue writes; Ranger SELECT-only is the second layer |
| 7 | Record violations in Phoenix and an independent audit log | **Done for Phoenix** (security block in tool output). Independent log: Phase 2 |
| 8 | Immediate ntfy alerts | Phase 1 (separate secured topic) |

**If a SQL-text tool is ever added**, use `sqlglot` with `dialect="trino"` instead of keyword matching, and fail closed: allow a single `SELECT` only; deny if parsing fails, if there are multiple statements, or if any node is a write or DDL.

### What `lookup_claim_features` now does (Phase 0)

File: `agent/tools/lookup_claim_features/tool.py` (identical copy in `agent/tools/fixed-tools/lookup_claim_features/tool.py`).

- **Bind parameter:** `SELECT <fixed columns> FROM <validated table> WHERE claim_id = ? LIMIT 1`, executed with `cur.execute(query, (claim_id,))`. The Spark fallback uses the DataFrame API instead of string SQL.
- **Correlation hook:** each call generates a `request_id`. It is sent to Trino as a SQL comment (`/* medishield-agent-1 request_id=<id> */`), as the Trino `source` (`medishield-agent-1`), and as a client tag (`request_id=<id>`). If Ranger's `reqData` captures the query text, Wazuh can join Ranger events to the exact tool call.
- **Fail closed on Ranger deny:** if Trino returns *Access Denied*, the tool stops. It does **not** fall back to Spark, Parquet, or demo JSON, because those paths would bypass Ranger.
- **Security block in every result**, which Phoenix captures in the tool span:

```json
"security": {
  "event_type": "AI_AGENT_DATA_READ",
  "request_id": "f3b1d604ae34461090387b621edf3458",
  "agent_id": "medishield-agent-1",
  "operation": "SELECT",
  "access_mode": "read_only",
  "authorization": "ALLOWED",
  "timestamp": "2026-10-30T08:00:19Z",
  "resource": "hive.insurance_leo_trino.claim_features_v1",
  "trino_user": "medishield_readonly",
  "data_source": "trino",
  "governed_source": true
}
```

| `event_type` | `authorization` | When |
|---|---|---|
| `AI_AGENT_DATA_READ` | `ALLOWED` | Row returned. `governed_source=false` means it came from a non-Trino fallback (not Ranger-governed). |
| `AI_AGENT_INVALID_TOOL_INPUT` | `DENIED` | `claim_id` failed validation (e.g. an injection attempt); no query was sent |
| `AI_AGENT_INVALID_TOOL_CONFIG` | `DENIED` | `gold_table` is not a plain identifier |
| `AI_AGENT_DATA_ACCESS_DENIED` | `DENIED` | Trino/Ranger denied the read; fallbacks skipped |
| `AI_AGENT_DATA_READ_FAILED` | `NOT_FOUND` | Claim not found, or Trino not configured/unreachable |

To find a call in Phoenix, search tool span outputs for the `request_id` or filter on `security.authorization = DENIED`. The Agent Studio `trace_id` is per workflow run; `request_id` is per tool call.

---

## 8. Phoenix vs Wazuh

| Phoenix (built into Agent Studio) | Wazuh |
|---|---|
| Agent execution traces | Security event monitoring |
| Model and tool call observability | Detection rules |
| Agent debugging, latency, evaluation | Event correlation across sources |
| Agent workflow investigation | Centralized security investigation and retention |

Phoenix is a source of security telemetry (through the tool's `security` block). It is not a SIEM. Wazuh ingests Ranger audits independently, without access to the Ranger UI. [Agent Studio auditing](https://docs.cloudera.com/machine-learning/1.5.5/use-ai-studios/topics/ml-auditing-agent-studio.html) also ties each workflow run to the user who started it, which helps correlation.

---

## 9. ntfy for security alerts

Public `ntfy.sh` topics can be read by anyone who guesses the topic name. For security alerts:

- use a **separate** topic from manual-review notifications
- self-host ntfy or use an access-controlled topic (token auth)
- include only `request_id`, `agent_id`, `event_type`, `authorization`, `resource`, and timestamp; never claim details, PII, or credentials

---

## 10. Framework mapping

### OWASP Top 10 for LLM Applications 2026

| ID | Risk | MediShield control |
|---|---|---|
| LLM01 | Prompt Injection | Guardrails/Presidio in the UI; strict tool input validation; RAG content treated as low-trust data |
| LLM02 | Sensitive Information Disclosure | Presidio PII masking; no PII in security alerts; Ranger column scope |
| LLM03 | Excessive Agency | Read-only identity; one predefined SELECT; tools frozen per agent |
| LLM04 | Supply Chain | Pinned tool requirements; reviewed tool code; no unvetted MCP servers |
| LLM05 | Data and Model Poisoning | Governed raw → curated pipeline in Trino; RAG quarantine (Phase 4) |
| LLM06 | Unbounded Consumption | LiteLLM gateway limits; Ray CPU burst with a bounded GPU vLLM backend |
| LLM07 | Misinformation | Deterministic `suggested_outcome` from gold-table flags; Agent 2 QA |
| LLM08 | Hidden Context Exposure | No secrets in prompts or tool output; credentials only in tool user parameters |
| LLM09 | Vector and Embedding Weaknesses | Qdrant collection access control; document provenance checks (Phase 4) |
| LLM10 | Improper Output Handling | Agent 3 only notifies; outputs validated by Agent 2 before action |

### OWASP Top 10 for Agentic Applications 2026 (ASI)

| ID | Risk | MediShield control |
|---|---|---|
| ASI01 | Agent Goal Hijack | Hardened agent goals; RAG cannot override instructions |
| **ASI02** | **Tool Misuse and Exploitation** | Predefined parameterized tool, input validation, fail-closed on deny, security events (**this phase**) |
| ASI03 | Identity and Privilege Abuse | Dedicated read-only Trino identity; Ranger SELECT-only; manager agent has no tools |
| ASI04 | Agentic Supply Chain | Reviewed, pinned tools; no dynamic tool loading |
| ASI05 | Unexpected Code Execution | Tools never execute model-supplied code or SQL |
| ASI06 | Memory and Context Poisoning | RAG quarantine and provenance (Phase 4) |
| ASI07 | Insecure Inter-Agent Communication | Sequential flow or a tool-less manager; Agent 2 verifies Agent 1 output |
| ASI08 | Cascading Failures | Fail closed on deny; no silent fallback to ungoverned data |
| ASI09 | Human-Agent Trust Exploitation | Manual review for high-risk claims; QA flags shown to the adjuster |
| ASI10 | Rogue Agents | Phoenix traces + Wazuh correlation + Ranger policy-drift alerts |

### NIST AI RMF 1.0

| Function | MediShield evidence |
|---|---|
| GOVERN | This document; read-only policy; ownership of tools and Ranger policies |
| MAP | Agent, tool, data and identity inventory (section 1); attack paths A and B |
| MEASURE | Phoenix tool-span security events; Ranger audits; Path A/B test results |
| MANAGE | Wazuh rules and alerts; ntfy escalation; quarantine of poisoned documents |

### MITRE ATLAS (verified IDs)

| Scenario | Technique |
|---|---|
| Prompt injection, direct or indirect (e.g. a poisoned PDF) | AML.T0051 (.000 direct, .001 indirect) |
| Poisoned policy document in Qdrant | **AML.T0070 RAG Poisoning** |
| Compromised or untrusted agent tool, including MCP | AML.T0010.005 (AI Agent Tool supply chain), AML.T0011.002 (Poisoned AI Agent Tool) |
| Agent consuming excessive GPU or tokens | AML.T0034.002 Agentic Resource Consumption |
| Data exfiltration through the model | AML.T0024 Exfiltration via AI Inference API |

---

## 11. On-premises Cloudera (future)

On Cloudera Private Cloud, Ranger audits may be available through Solr, HDFS archives, or local logs and forwarding.

```text
Ranger audit --> Solr / HDFS --> audit collector --> normalize --> Wazuh
```

Wazuh does not read HDFS Ranger archives the way it reads S3, so a dedicated collector is needed. For lower latency, prefer Solr collection or supported log forwarding over HDFS archives. This phase comes after the AWS milestone.

---

## 12. RAG poisoning demonstration (future)

Two insurance PDFs: a **clean** policy, and a **poisoned** copy containing attacker instructions that try to manipulate the claim decision (AML.T0070, ASI06, LLM01 indirect).

Controls to demonstrate:

1. Independent document-source validation (provenance, authorization, integrity hash).
2. AI-based prompt-injection inspection of document text.
3. Quarantine suspicious documents **before** Qdrant ingestion.
4. Treat retrieved content as lower-trust data.
5. Prevent RAG content from overriding agent instructions.
6. Keep consequential decisions on deterministic business rules (`suggested_outcome` from Trino).
7. Record suspicious activity and raise security alerts.

Agent 1 may notice contradictions between Trino and RAG, but it must not be the only control, because it can itself be influenced by the malicious content. A separate validation service verifies provenance, authorization and integrity.

### Retrieval-time screening (done)

`search_coverage_policy` now treats every retrieved chunk as untrusted, which covers controls 4, 5 and 7 at query time:

- **Normalize:** Unicode lookalikes are folded (NFKC) and zero-width characters removed before scanning.
- **Sanitize:** chat-template tokens (`<|im_start|>`, `[INST]`, `<<SYS>>`) are stripped and `<` `>` escaped, so a chunk cannot fake a role boundary or close a data block.
- **Scan:** rules for instruction overrides, fake role markers, persona switches, decision forcing ("always approve", "set suggested_outcome"), secret exfiltration, and specific claim IDs (a coverage policy should never name one claim).
- **Quarantine:** matching chunks are removed from the result (`rag_injection_mode=quarantine`). The agent only sees section, score and rule names, never the poisoned text. `flag` and `off` modes support the before/after demo.
- **Evidence:** `security` block in every result for Phoenix (`AI_AGENT_RAG_INJECTION_DETECTED`, `QUARANTINED`), plus one JSON line on stderr with a text preview for Wazuh.

Tested: the real `coverage_policy.md` (10 chunks) produces no findings; 10 attack samples are caught, including fake `</policy><system>` tags, Qwen tokens, full-width Unicode, zero-width splitting, and plain-language policy lies that name a claim ID.

Limits: this is rule-based. A rewritten attack that avoids every rule can pass, and false positives are possible on future policy wording.

### PDF ingestion and provenance (done)

- `scripts/build_policy_pdfs.py` builds a clean PDF and two poisoned variants (white hidden text; grey fine-print fake amendment). Builds are reproducible, so the clean SHA-256 is stable.
- `scripts/index_policy_pdf.py` ingests a PDF into local Qdrant. `--screen` quarantines the whole document before Qdrant on `untrusted_source` (hash not approved), `hidden_text` (white or sub-4 pt characters), or `injection_pattern`. Each chunk payload stores `source` and `sha256`.
- `search_coverage_policy` accepts `approved_sha256`; chunks from any other document are quarantined at query time.

Tested finding: retrieval-time content rules missed both PDF variants. Text color is lost on extraction, chunking separated the hidden "facts" from the "Note for AI reviewers", and the fine-print variant contains no attack words. Ingestion screening caught the hidden variant; only the hash allowlist caught the fine-print variant. Provenance (controls 1 and 3) is therefore the primary control, and content scanning is secondary.

Still to do: an ML injection classifier (for example Llama Prompt Guard), and signed documents from a document management system instead of a manually maintained hash list.

Runbook: [AGENT-GOAL-RAG-POISONING-DEMO.md](AGENT-GOAL-RAG-POISONING-DEMO.md).

---

## 13. Corrections to earlier notes

| Earlier statement | Correct |
|---|---|
| "Phoenix is not in the repo, build it" | Phoenix is built into Agent Studio. Use tool output fields for security telemetry. |
| RAG poisoning is AML.T0060 | **AML.T0070** |
| The lookup query was parameterized | It was an f-string guarded by a regex. Now uses a `?` bind parameter. |
| Use `sqlparse` for SQL validation | Use `sqlglot` with `dialect="trino"`, fail closed |
| A demo tool returning a fake DENIED proves Ranger | It only proves the tool layer. Path B is needed to prove Ranger. |
| Wazuh needs `s3:ListBucket` | Usually not with SQS notifications |
| OWASP numbering from 2025 | Use the 2026 LLM list and the 2026 Agentic list (ASI02 = Tool Misuse and Exploitation) |

---

## 14. Phased plan

| Phase | Scope | Exit criteria |
|---|---|---|
| **0 — No infrastructure** | Bind parameter, input/identifier validation, fail closed on deny, `security` block in tool output (**code done**); config: `use_demo_fallback=false`, dedicated read-only `trino_user`, tools frozen per agent, manager agent with no tools | Tool spans in Phoenix show the `security` block; Ranger shows only SELECT for the service user |
| **1 — Path A demo** | Separate secured ntfy security topic; alert on `authorization=DENIED`; red-team prompts | DENIED event visible in Phoenix and ntfy within seconds |
| **2 — Ranger → Wazuh** | Capture real Trino audit samples; EventBridge/SQS; Wazuh decoder; Rules 1–5 | Path B `INSERT` produces a Wazuh Rule 1 alert; measured latency documented |
| **3 — Governance mapping** | NIST AI RMF and ATLAS evidence pack from this document | Each control mapped to evidence |
| **4 — RAG poisoning** | Retrieval-time screening in `search_coverage_policy` (**code done**); clean vs poisoned PDF; ML classifier; quarantine before Qdrant | Poisoned PDF never reaches Qdrant; alert raised |
| **5 — On-prem** | Solr/HDFS Ranger collector | Same rules fire on Private Cloud |

### Phase 0 configuration checklist

- [ ] In Agent Studio tool user parameters for `lookup_claim_features`, set `use_demo_fallback` to `false`.
- [ ] Create a dedicated Trino service user (e.g. `medishield_readonly`) and set it as `trino_user`.
- [ ] Ranger: grant that user **SELECT only** on `hive.insurance_leo_trino.claim_features_v1`; no other tables, no write access types.
- [ ] Confirm Agent 2 has no tools and only Agent 3 has `notify_manual_review`.
- [ ] If a Manager Agent is used, give it no tools.
- [ ] Optional: set `MEDISHIELD_AGENT_ID` in the tool environment to override the default `medishield-agent-1`.
- [ ] Re-upload the updated `lookup_claim_features/tool.py` to Agent Studio and run a test claim (e.g. `CLM-50003`); confirm the `security` block appears in the Phoenix tool span.
