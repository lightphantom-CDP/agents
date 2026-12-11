"""MediShield claim review crew on the Mistral Agents SDK.

The Agent Studio hierarchical workflow, rebuilt: a manager with no claim tools and three specialist
subagents. `mistral agents serve` / `deploy` load `agent` from this file.

Agent Studio           -> here
Manager (no tools)     -> agent (root)
Agent 1 adjudication   -> adjudicator: lookup_claim_features, search_coverage_policy
Agent 2 QA             -> qa_reviewer: no tools
Agent 3 escalation     -> escalation_notifier: notify_manual_review
Custom guardrail       -> guard.CrewGuard on every agent
"""

from __future__ import annotations

import os

from mistralai import agents

import instructions
from claim_tools import lookup_claim_features, notify_manual_review, search_coverage_policy
from guard import CrewGuard

MODEL = os.getenv("MISTRAL_MODEL", "mistral-large-latest")
SPECIALIST_MODEL = os.getenv("MISTRAL_SPECIALIST_MODEL", "") or MODEL

# The tools read these as environment variables. A managed deployment stores them in the Mistral
# workspace secret manager; a local run reads them from the session environment instead.
TOOL_SECRETS = ("OPENAI_API_KEY", "TRINO_PASSWORD", "TRINO_JWT", "NTFY_TOPIC")


def tool_secrets() -> dict[str, agents.MistralSecret] | None:
    if os.getenv("MEDISHIELD_WORKSPACE_SECRETS", "").strip().lower() not in ("1", "true", "yes"):
        return None
    return {name: agents.MistralSecret.workspace(name, worker_env=True) for name in TOOL_SECRETS}


adjudicator = agents.Subagent(
    name="adjudicator",
    description="Primary claims adjudication copilot: reads governed claim facts and coverage policy, "
    "returns Approved, Partial approval, Rejected or Manual review with reasons.",
    instructions=instructions.ADJUDICATOR,
    model=SPECIALIST_MODEL,
    temperature=0,
    tools=[lookup_claim_features, search_coverage_policy],
    hooks=[CrewGuard(agent="adjudicator")],
)

qa_reviewer = agents.Subagent(
    name="qa_reviewer",
    description="Internal QA and compliance reviewer: audits the adjudicator's answer, returns PASSED or FLAGGED.",
    instructions=instructions.QA_REVIEWER,
    model=SPECIALIST_MODEL,
    temperature=0,
    tools=[],
    hooks=[CrewGuard(agent="qa_reviewer")],
)

escalation_notifier = agents.Subagent(
    name="escalation_notifier",
    description="Escalation officer: sends a manual-review alert to the senior adjuster queue. "
    "Only for Manual review claims.",
    instructions=instructions.ESCALATION_NOTIFIER,
    model=SPECIALIST_MODEL,
    temperature=0,
    tools=[notify_manual_review],
    hooks=[CrewGuard(agent="escalation_notifier")],
)

agent = agents.Agent(
    name="medishield-claim-review",
    description="MediShield claim review crew: adjudication, QA and escalation for insurance claims adjusters.",
    model=MODEL,
    instructions=instructions.MANAGER,
    temperature=0,
    tools=[],
    hooks=[CrewGuard(agent="manager", user_facing=True)],
    subagents=[adjudicator, qa_reviewer, escalation_notifier],
    secrets=tool_secrets(),
)
