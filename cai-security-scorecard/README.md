# CAI Security Scorecard

Multi-agent Cloudera Agent Studio workflow that automatically checks a customer's
Cloudera AI (CAI) AI-workflow application and gives it a **0–100 security score and grade A–F**,
with evidence and a remediation roadmap.

- **8 agents**: Orchestrator, Platform & Identity, Code & Supply Chain, Data Privacy,
  Agent Configuration, Governance, Red Team, Scoring & Report
- **7 Python tools**, **57 checks**, **8 weighted domains**, mapped to OWASP LLM Top 10 (2025),
  OWASP Agentic Top 10, NIST AI RMF and Indonesia UU PDP
- **Deterministic scoring**: the LLM explains, the `compute_security_score` tool scores

Start with [`DESIGN.md`](DESIGN.md) (architecture, flow diagrams, scoring model, setup),
then [`AGENT-GOALS.md`](AGENT-GOALS.md) (copy-paste agent and task text).

## Layout

```text
cai-security-scorecard/
├── DESIGN.md                      # full design: agents, tools, diagrams, scoring, Agent Studio steps
├── AGENT-GOALS.md                 # role / backstory / goal / tasks for Agent Studio
├── agent/tools/
│   ├── cai_platform_posture/      # IAM + NET via CAI API v2 and CDP CLI output
│   ├── code_supply_chain_scan/    # secrets, SAST, pip-audit, pinning, model artifacts
│   ├── pii_data_scan/             # NIK, NPWP, +62 phone, email, cards, SSN
│   ├── agent_workflow_inspector/  # agents, tools, guardrails, LLM, limits, MCP
│   ├── governance_questionnaire/  # attested controls with evidence
│   ├── redteam_probe/             # attack library + detectors (attacks.json)
│   └── compute_security_score/    # deterministic score (checks_catalog.json)
├── scripts/
│   ├── run_assessment.py          # local (no LLM, CI gate) or deployed-workflow mode
│   └── mock_target.py             # weak / hardened fake Agent Studio endpoint for testing
└── examples/                      # insurance-demo manifest, questionnaire, config, sample scorecard
```

## Quick start (CAI session, no LLM)

```bash
pip install -r cai-security-scorecard/agent/tools/code_supply_chain_scan/requirements.txt
export WORKFLOW_DATA_DIRECTORY=/home/cdsw/workflow_data
mkdir -p $WORKFLOW_DATA_DIRECTORY/questionnaires
cp cai-security-scorecard/examples/questionnaire.insurance-demo.json $WORKFLOW_DATA_DIRECTORY/questionnaires/insurance-demo.json

python cai-security-scorecard/scripts/run_assessment.py \
  --config cai-security-scorecard/examples/assessment_config.insurance-demo.json
# report: $WORKFLOW_DATA_DIRECTORY/security_assessments/insurance-demo-<date>/scorecard.md
```

Add `--min-score 70` to use it as a deployment gate (exit code 1 below 70).

To try the red-team tool without a deployment, start `python cai-security-scorecard/scripts/mock_target.py --profile weak`,
then set `redteam_probe.enabled=true`, `target_url` and `authorized_targets` to `http://127.0.0.1:8765` in the config.

Sample output: [`examples/sample_scorecard.insurance-demo.md`](examples/sample_scorecard.insurance-demo.md).

## Agent Studio

Follow [`DESIGN.md` §8](DESIGN.md#8-build-it-in-agent-studio-step-by-step): create the 7 tools from `agent/tools/`,
the 8 agents and 9 tasks from `AGENT-GOALS.md`, deploy, then schedule `run_assessment.py --mode workflow` as a CAI Job.
