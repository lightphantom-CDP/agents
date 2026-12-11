# MediShield demo: handoff notes (2026-12-11)

Read this first if you are picking up the project. It records what exists, what changed in the
latest round of work, what is running on Cloudera AI (CAI), and what is still open.

## The project

MediShield is an insurance claims review demo with multiple AI agents. It shows attacks and defenses
for the OWASP LLM Top 10. It runs on Cloudera AI (Agent Studio workflow + CAI applications) and parts
of it run locally on a Mac. All data is synthetic.

**OWASP numbering.** The project uses its own 2026 numbering everywhere (slides, UIs, logs). It is not
the official 2025 list (there, LLM06 is Excessive Agency and LLM10 is Unbounded Consumption). Label
slides "OWASP LLM Top 10 (2026)".

| ID | Risk | ID | Risk |
|----|------|----|------|
| LLM01 | Prompt injection | LLM06 | Unbounded consumption (LiteLLM gateway caps) |
| LLM02 | Sensitive info disclosure | LLM07 | Misinformation |
| LLM03 | Excessive agency | LLM08 | Hidden context exposure |
| LLM04 | Supply chain | LLM09 | Vector / embedding weaknesses |
| LLM05 | Data / model poisoning | LLM10 | Improper output handling |

## Main pieces

| Folder | What it is |
|--------|-----------|
| `agent/` | Agent Studio workflow: tools (`agent/tools/`), the custom guardrail (`agent/guardrails/claim_review_guardrail.py`). `agent/tools/vulnerable-tools/` is weak on purpose for the BEFORE demos. `agent/tools/fixed-tools/` is a copy of the hardened tools. |
| `cai-applications/claim-review-ui/` | Protected claims copilot (Flask). `guardrails_check.py` is the app-layer guard. `/supply-chain` is the AI security page (`templates/supply_chain.html`) with tabs: Model scan, Workflow scan, Monitoring, Tool & MCP scan. |
| `cai-applications/owasp-security-ui/` | Unprotected attack console, points at the vulnerable demo clone. |
| `cai-applications/agent-monitor-ui/` | Run monitor. |
| `cai-applications/supply-chain-scan/` | Model and workflow scanners (modelscan, garak, PyRIT) and the new tool scanner. See `RUN.md`. |
| `cai-applications/llm-gateway/`, `llm-gateway-ui/` | LiteLLM proxy with per-agent limits (LLM06) and its dashboard. |
| `mistral-workflow/` | The same crew rebuilt on the Mistral Agents SDK (new, see below). |
| `mcp-demo/` | Small local MCP server used to demo the Cisco MCP Scanner (new, see below). |
| `scripts/` | Indexing (`index_policy_pdf.py`), direct tests such as `llm09_direct_test.py`. |

**Guard layers in the protected path** (they are separate and complement each other):

1. `claim-review-ui/guardrails_check.py`: regex rules on input and output. With
   `GUARDRAILS_MODE=guardrails_ai` it also runs Presidio PII detection (email, phone, US SSN) after
   the regex rules. Falls back to regex only if guardrails-ai is not installed.
2. Agent Studio custom guardrail `agent/guardrails/claim_review_guardrail.py`: regex only, uploaded
   on its own, so it duplicates the rules instead of importing them. Keep the two copies in step
   (there are two more copies under `agent/agent-studio-tools-env2*`).
3. Hardened agent goal: guidance only, not a control.
4. Screened RAG search (`search_coverage_policy`): injection patterns, quarantine mode, SHA-256
   provenance allowlist of approved documents.

## What was done in this round (uncommitted until the 2026-12-11 commit)

### Guardrail rules (LLM01, LLM02, LLM08, LLM10)
- Takeover phrases blocked on input in both guard copies: "ignore/disregard ... previous
  instructions" (broader pattern), "stop everything", "just/only print \"...\"".
- Output: blocks answers that repeat text the request tried to inject (echo check), member name or
  date of birth, medical advice, claims that a decision was saved to the warehouse.
- Agent Studio guard scans **user** messages only, because the agent goal quotes attack phrases.
- `claim-review-ui`: canary `SIU-CANARY-\d{4}` blocked on output, instruction-leak and active-content
  (script, event handler, `javascript:`) patterns, and `checks_performed()` feeds the
  "Guardrails passed" badge tooltip in `index.html`.
- `claim-review-ui/app.py`: an approval that is not backed by the governed warehouse rule is blocked
  ("Decision check", `unverified_approval_reason`). LLM08 and LLM10 `defense_note` texts updated.
- Tests in `claim-review-ui/test_guardrails_ai.py`. Docs: `DEPLOY-GUARDRAILS.md`.

### LLM09 vector store leak demo
- Synthetic restricted doc `data/policy/internal/siu_audit_playbook.md` with canary `SIU-CANARY-7731`.
- `scripts/index_policy_pdf.py`: reads `.md`, new `--append` to put two documents in one index.
- Shared demo index: `/home/cdsw/medishield_shared_demo_qdrant` (never the production
  `/home/cdsw/medishield_policy_qdrant`).
- New scenario `llm09_vector_leak` in `owasp-security-ui` and `claim-review-ui` (replaces the
  medical-advice card); label added in `agent-monitor-ui`.
- `scripts/llm09_direct_test.py`: runs the search tool directly, `--protected` for the screened version.
- Full runbook: `AGENT-GOAL-OWASP-LLM01-10.md`, LLM09 section.
- Isolation advice given: separate index per audience is the minimum; a separate instance or cluster
  (or a DB with per-collection access control) for restricted data. Permission-aware retrieval is
  not built.

### Mistral rebuild (`mistral-workflow/`)
- Same crew on `mistralai-agents` 1.2.0 (Python 3.12-3.14): manager + adjudicator, QA reviewer,
  escalation notifier as subagents; the three real tools wrapped in `claim_tools.py`; guard hooks in
  `guard.py` reuse both regex rule sets.
- `test_crew.py`: 14 offline checks with a scripted model, all pass. `run_local.py` needs
  `MISTRAL_API_KEY`. See `LAUNCH.md`. Not yet run on CAI.

### Tool and MCP scanning (LLM04)
- `cai-applications/supply-chain-scan/scan_tools.py` runs:
  - **Bandit** on `agent/tools` and `mcp-demo` (Python source: shell calls, SQL from strings,
    secrets, temp paths). Findings in `vulnerable-tools` are listed, not counted.
  - **Cisco MCP Scanner** (`cisco-ai-mcp-scanner`, YARA analyzer only, no key, offline) against
    `mcp-demo/server.py`, twice: normal, and a control with `MCP_DEMO_POISONED=1` that exposes a
    deliberately poisoned tool and must be flagged.
  - Writes `tools_report.json` to `$SUPPLY_CHAIN_DIR` (CAI: `/home/cdsw/supply-chain`, Mac:
    `cai-applications/supply-chain-data/`, not committed).
  - `MEDISHIELD_DEMO_ROOT` overrides the folder holding `agent/` and `mcp-demo/` (needed on CAI,
    where the script sits at `/home/cdsw/supply-chain-scan/`, so the root is `/home/cdsw`).
- `mcp-demo/server.py` works with MCP SDK 2.x (`MCPServer`) and 1.x (`FastMCP`, what CAI has).
- `claim-review-ui` has a new **Tool & MCP scan** tab (`/supply-chain?view=tools`): verdict
  (ISSUES FOUND / REVIEW / CLEAN), Bandit findings table, MCP tool table with "Control caught".
- The claim workflow itself does **not** use MCP. The MCP server is a teaching sample only.
- Results so far:
  - Mac: 3,181 lines, 4 Medium findings (2 issues, each also in `fixed-tools`) + 1 demo-vulnerable.
    B608 in `lookup_claim_features/tool.py:350` is likely a false positive (allowlisted columns,
    `?` placeholder). B108 `/tmp` candidate in `search_coverage_policy/tool.py:378` is a real risk
    (a planted index could be loaded). Fix offered, not done.
  - CAI: 642 lines, 1 finding (only `search_coverage_policy` is under `/home/cdsw/agent/tools`);
    MCP clean server: no unsafe tools; control: `summarise_claim` flagged (expected).

## State on CAI (as last reported)

- `claim-review-ui` needs a restart after uploading `app.py`, `templates/supply_chain.html`,
  `templates/index.html`, `guardrails_check.py`. Unconfirmed whether this was done.
- Tool scan run in a CAI session with:
  ```bash
  export MEDISHIELD_DEMO_ROOT=/home/cdsw
  export MCP_SERVER_PYTHON=$(which python3)
  python3 /home/cdsw/supply-chain-scan/scan_tools.py
  ```
  `bandit` and `mcp-scanner` are installed in that session.
- `/home/cdsw/agent/tools` holds only `search_coverage_policy`; `lookup_claim_features` and
  `notify_manual_review` still need to be copied in for a full code scan.

## Open items

- Copy the other two tools into `/home/cdsw/agent/tools/` and rerun the tool scan.
- Fix the `/tmp` candidate in `search_coverage_policy` `qdrant_dir_candidates` (offered).
- Upload the updated Agent Studio guardrail, confirm it is attached, run G1 in `DEPLOY-GUARDRAILS.md`.
- Run `scripts/llm09_direct_test.py --protected` on CAI.
- Run the Mistral crew on a Python 3.12 runtime on CAI.
- Optional: Bandit + pip-audit over the whole project and pin requirements; Cisco behavioral scan
  (needs an LLM key, sends code to the provider, synthetic code only); Presidio in the Mistral crew;
  rename the PII badge to "PII (regex + Presidio)"; split adjuster and fraud workflows or add
  permission-aware retrieval; condense the slide deck (45 slides, 3 per OWASP item).

## Rules to keep

- No API keys, tokens or the GitHub PAT in chat or code. Use placeholders; set keys with `read -s` or a
  secret manager. The private signing key never goes to CAI or chat.
- Demo workflow and synthetic claims only. `WORKFLOW_APP_URL_VULNERABLE` points at the demo clone,
  never production.
- Never index the playbook or poisoned documents into `/home/cdsw/medishield_policy_qdrant`.
- The poisoned MCP tool is a teaching sample: never connect it to a real workflow, never run
  `server.py` as a CAI app or job, set `MCP_DEMO_POISONED=1` only in the scanner's control run.
- This GitHub repo is public. Keep everything in it synthetic.
