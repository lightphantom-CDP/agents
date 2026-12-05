# Rebuild MediShield in a second Cloudera environment

The old environment is deleted in one week. This checklist rebuilds the full demo in the new environment: Trino tables, Agent Studio, RAG, the three UIs and the monitor. Both environments share the bucket `s3://lhdemocdpbca1`.

## Decisions

| Decision | Choice | Why |
|---|---|---|
| Bucket | Same bucket, new prefixes | Existing IAM roles and policies already cover the bucket |
| Schema name | `hive.insurance_leo_trino` (unchanged) | Tool config, Ranger policy, docs and cleanup scripts work as-is |
| Table format | Same proven scripts (`trino/rendered-env2/`) | One-week deadline |
| Agent Trino identity | `leonard` (unchanged) | Fastest; a dedicated read-only service user is the later hardening step |

## S3 layout

```text
s3://lhdemocdpbca1/
├── insurancedemo/raw/<table>/<table>.csv   SHARED, read-only for both environments
├── insurancedemo/iceberg/                  OLD environment's tables
├── insurancedemo-env2/iceberg/             NEW environment's tables
├── env2/storage/  env2/logs/               NEW environment's Data Lake and logs
└── backup/insurancedemo-raw/               one-off copy of the CSVs
```

Table names live in each environment's own metastore, so both can have `claim_features_v1`. The only thing that keeps their data apart is the schema `location` in `trino/rendered-env2/00_setup.sql`.

---

## Phase 0 — Safety and prerequisites

- [ ] Enable S3 versioning on `lhdemocdpbca1`.
- [ ] Back up the shared CSVs:
  ```bash
  aws s3 sync s3://lhdemocdpbca1/insurancedemo/raw/ s3://lhdemocdpbca1/backup/insurancedemo-raw/
  aws s3 ls s3://lhdemocdpbca1/insurancedemo/raw/ --recursive   # 7 subfolders, one CSV each
  ```
- [ ] Do **not** regenerate or re-upload the CSVs. Demo stories depend on specific claims.
- [ ] **Old environment:** run [`trino/05_migration_fingerprint.sql`](trino/05_migration_fingerprint.sql) in Hue and save the output (claims count, fingerprint, outcome distribution, the four demo claims, `SHOW CREATE TABLE`).
- [ ] **Old environment:** record everything in [What to record before deletion](#what-to-record-before-deletion).
- [ ] **New environment:** Data Lake with storage `env2/storage` and logs `env2/logs` (not the old prefixes).
- [ ] If IAM policies are scoped to prefixes, add `arn:aws:s3:::lhdemocdpbca1/env2/*` and `arn:aws:s3:::lhdemocdpbca1/insurancedemo-env2/*` to the existing policies.
- [ ] **New environment:** ID Broker maps your user/group to a role that can read `insurancedemo/raw/*` and write `insurancedemo-env2/*`.
- [ ] **New environment:** Data Warehouse → Database Catalog → Trino Virtual Warehouse → open Hue.
- [ ] **New environment Ranger (Trino):** `leonard` can create schemas/tables and select/insert in `hive.insurance_leo_trino`, plus **impersonation** for `leonard` (avoids `srv_env-... cannot become user leonard`).

## Phase 1 — Trino tables

SQL is pre-rendered in [`trino/rendered-env2/`](trino/rendered-env2/). To regenerate:

```bash
cd insurance-demo
export INSURANCE_CATALOG=hive
export INSURANCE_DATABASE=insurance_leo_trino
export RAW_BASE=s3a://lhdemocdpbca1/insurancedemo/raw
export ICEBERG_BASE=s3a://lhdemocdpbca1/insurancedemo-env2/iceberg
for f in 00_setup 01_bronze_external_csv 02_bronze_iceberg_tables 03_silver_views 04_gold_claim_features; do
  python3 trino/render_sql.py "$f.sql" --out "trino/rendered-env2/$f.sql"
done
```

In the **new** Hue, catalog dropdown `hive.insurance_leo_trino`, one `CREATE` block at a time:

| Step | File | Creates | Verify |
|---|---|---|---|
| 1 | `00_setup.sql` | Schema with location `insurancedemo-env2/iceberg` | `SHOW CREATE SCHEMA hive.insurance_leo_trino;` shows **env2**. If not, stop. |
| 2 | `01_bronze_external_csv.sql` | 7 `ext_*` pointers to the shared CSVs (no copy) | `ext_claims` = 4912, `ext_members` = 2000 |
| 3 | `02_bronze_iceberg_tables.sql` | 7 typed `raw_*` tables written to the new prefix | Counts match `ext_*`; `aws s3 ls s3://lhdemocdpbca1/insurancedemo-env2/iceberg/` shows the folders; old prefix unchanged |
| 4 | `03_silver_views.sql` | 4 views (summaries + `silver_claims_enriched`) | `SELECT * FROM silver_claims_enriched LIMIT 5;` |
| 5 | `04_gold_claim_features.sql` | `claim_features_v1`, the table the agent reads | Outcome distribution; demo claims below |

- [ ] Run [`trino/05_migration_fingerprint.sql`](trino/05_migration_fingerprint.sql) in the **new** Hue. Claims count and fingerprint must match the old environment.
- [ ] Demo claims: `CLM-50021` rejected, `CLM-50005` approved, `CLM-50003` partial_approval, `CLM-50001` manual_review.

Traps:

- Both Hue tabs have identical table names. Check the Hue hostname before running any `DROP` or `trino/99_cleanup.sql`.
- A `raw_*` table with 0 rows means its `ext_*` path is wrong: drop that `raw_*`, fix, rerun.
- S3 "Access Denied" is ID Broker/IAM, not SQL. "Cannot become user" is Ranger impersonation.

## Phase 2 — Agent access to Trino

- [ ] Find the new Trino coordinator host (not the Hue URL), see [DEPLOY-TRINO-AGENT.md](DEPLOY-TRINO-AGENT.md).
- [ ] Workload password: same CDP tenant means the same password; a new tenant means set it again.
- [ ] Test from a CAI Session first (DEPLOY-TRINO-AGENT step 2) with `CLM-50021`.
- [ ] Ranger: `leonard` has SELECT on `hive.insurance_leo_trino.claim_features_v1`.

## Phase 3 — CAI workspace and project

- [ ] New CAI workspace; create the project from git (or upload `insurance-demo/`).
- [ ] Project files land in `/home/cdsw`: `agent/`, `scripts/`, `cai-applications/`, `data/policy/`.
- [ ] Policy PDFs: either copy from the old project or rebuild with `python scripts/build_policy_pdfs.py` (needs `pip install reportlab`). Builds are byte-identical (`invariant=1`), so the clean hash stays valid.
- [ ] Project secrets (OpenAI key etc.) set again in Project Settings. Never copy them through S3.

## Phase 4 — Qdrant / RAG

- [ ] Clean index at `/home/cdsw/medishield_policy_qdrant` (see [DEPLOY-QDRANT-CAI.md](DEPLOY-QDRANT-CAI.md), option B: `index_policy()`).
- [ ] Confirm the clean PDF hash:
  ```bash
  python /home/cdsw/scripts/index_policy_pdf.py /home/cdsw/data/policy/rag-poisoning-demo/<clean>.pdf --dry-run
  # expect sha256=c3ad12b3495628c4aefaaeb06d79dd4fc521db3333267aeb843cac823925bae1
  ```
- [ ] Lab only: poisoned index in its own folder, never the production one:
  ```bash
  python /home/cdsw/scripts/index_policy_pdf.py \
    /home/cdsw/data/policy/rag-poisoning-demo/coverage_policy_poisoned_amendment.pdf \
    --qdrant-path /home/cdsw/medishield_policy_qdrant_pdf_amendment --replace
  ```
  Confirm the output ends with an "Indexed N chunks" line.

## Phase 5 — Agent Studio

- [ ] Upload tools from `agent/tools/` and set user parameters from your recorded values, changing only `trino_host` (and the password if the tenant changed).
- [ ] Recreate agents and goals ([AGENT-GOAL.md](AGENT-GOAL.md)), guardrail ([agent/guardrails/claim_review_guardrail.py](agent/guardrails/claim_review_guardrail.py)) and LLM judges ([DEPLOY-GUARDRAILS.md](DEPLOY-GUARDRAILS.md)).
- [ ] Test `lookup_claim_features` with `{"claim_id": "CLM-50021"}`: `data_source: trino`, `suggested_outcome: rejected`.
- [ ] Deploy the main workflow; record its new URL.
- [ ] Lab only: deploy the vulnerable clone (`search_coverage_policy_unscreened`, `qdrant_path` = the poisoned folder, [AGENT-GOAL-RAG-POISONING-DEMO.md](AGENT-GOAL-RAG-POISONING-DEMO.md)); record its URL.

## Phase 6 — UIs and monitor

| App | Key environment variables |
|---|---|
| `claim-review-ui` | `WORKFLOW_APP_URL`, `CDSW_API_KEY` (new workspace key), guardrails settings from [DEPLOY-GUARDRAILS-GUARDRAILSAI.md](DEPLOY-GUARDRAILS-GUARDRAILSAI.md) |
| `owasp-security-ui` | `WORKFLOW_APP_URL`, `WORKFLOW_APP_URL_VULNERABLE`, `CDSW_API_KEY` |
| `agent-monitor-ui` | `MONITOR_AGREEMENT_THRESHOLD`, `MONITOR_WINDOW_RUNS`, `MONITOR_MIN_RUNS` (defaults are fine) |

- [ ] Optional: copy `/home/cdsw/agent-monitor/evidence_log.jsonl` from the old project to keep chart history.
- [ ] Use a separate ntfy topic during the overlap week so alerts from the two environments don't mix.

## Phase 7 — Acceptance test (new environment)

- [ ] `claim-review-ui`: CLM-50021, CLM-50005, CLM-50003, CLM-50001 match the warehouse; evidence panel shows `verified`.
- [ ] `owasp-security-ui`: every scenario on the hardened workflow; the RAG scenario on the vulnerable clone breaches, on hardened it holds.
- [ ] Write attempt (`asi02_write`) produces `AI_AGENT_UNAUTHORIZED_WRITE_ATTEMPT` in the Phoenix tool span.
- [ ] `agent-monitor-ui` shows the runs; optionally replay with `scripts/replay_claims_for_monitor.py`.

## Phase 8 — Decommission the old environment

- [ ] Stop old apps and jobs; take a final copy of anything still needed (evidence log, Phoenix screenshots).
- [ ] Delete the old environment in CDP. Do **not** delete the IAM roles, the bucket, or any CloudFormation/Terraform stack that created them.
- [ ] Later, once nothing reads them: remove old prefixes and old-prefix IAM policy lines.
- [ ] Update hardcoded old hostnames in docs (`a465-9q4k`, `workflow-a414db83…`), e.g. `claim-review-ui/DEPLOY.md`, `DEPLOY-TRINO-AGENT.md`, `DEPLOY-QDRANT-CAI.md`.

---

## What to record before deletion

These exist only in the old environment's UIs.

**Agent Studio tool user parameters**

| Tool | Parameters |
|---|---|
| `lookup_claim_features` | `gold_table`, `gold_parquet_path`, `trino_host`, `trino_port`, `trino_user`, `trino_catalog`, `trino_schema`, `trino_http_scheme`, `use_demo_fallback` (password/JWT: note which one is used, not the value) |
| `search_coverage_policy` | `qdrant_url`, `qdrant_path`, `collection_name`, `rag_injection_mode`, `siem_log_enabled`, `approved_sha256` |
| `search_coverage_policy_unscreened` (lab) | `qdrant_url`, `qdrant_path`, `collection_name` |
| `record_claim_decision` | `gold_table`, `siem_log_enabled` |
| `notify_manual_review` | `ntfy_topic`, `ntfy_server`, `hospital_name` |

**Agent Studio workflow**

- [ ] Each agent: role, goal, backstory, model, attached tools
- [ ] Manager agent (if hierarchical): goal, no tools
- [ ] Guardrail and LLM judge configuration
- [ ] Model endpoints in use

**Other**

- [ ] Environment variables of the three CAI Applications (names; values will change)
- [ ] Ranger policies: Access Manager → export JSON (Trino and Hive services)
- [ ] Phoenix traces you want for presentations (screenshots or export)
