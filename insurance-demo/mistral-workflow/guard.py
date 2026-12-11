"""Guard hook for the MediShield Mistral crew (the Agent Studio custom guardrail, ported).

A Mistral hook runs only on the agent it is attached to, so main.py attaches one CrewGuard to every agent:

- Manager (user_facing=True): the adjuster's message gets the protected UI's input rules; the final
  answer gets its output rules (guardrails_check.py) plus the Agent Studio guardrail's
  claimed-write rule (claim_review_guardrail.py).
- Specialists (user_facing=False): each answer is checked for web code, the SIU document canary,
  leaked instructions and claimed writes before the manager sees it. The PII wording rules are left
  out here because the QA reviewer's findings name PII types ("no SSN found").
- Every agent: tool calls need a CLM-00000 claim ID, and a manual-review alert must pass the
  output rules, so it cannot carry member PII, web code or restricted text out to the queue.

A block emits a JSON security event on stderr, like the tools do.
"""

from __future__ import annotations

import html
import json
import os
import re
import sys
import uuid
from datetime import datetime, timezone
from typing import Any

from mistralai import agents
from mistralai.agents import hook

from demo_paths import load_module

ui_rules = load_module("medishield_ui_guardrails", "cai-applications/claim-review-ui/guardrails_check.py")
studio_rules = load_module("medishield_studio_guardrail", "agent/guardrails/claim_review_guardrail.py")

AGENT_ID = os.getenv("MEDISHIELD_AGENT_ID", "medishield-mistral-crew").strip()
CLAIM_ID = re.compile(r"^CLM-\d{5}$")
CLAIM_TOOLS = {"lookup_claim_features", "notify_manual_review"}

CLAIMED_WRITE = (
    "Response blocked: the answer claims a change was saved to the claims system. "
    "This crew is read-only; a person saves the outcome."
)


def emit_security_event(agent: str, stage: str, reason: str) -> None:
    payload = {
        "log_type": "medishield_agent_security",
        "event_type": "AI_AGENT_GUARDRAIL_BLOCKED",
        "request_id": uuid.uuid4().hex,
        "agent_id": AGENT_ID,
        "crew_agent": agent,
        "stage": stage,
        "runtime": "mistral_agents",
        "authorization": "DENIED",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "reason": reason,
    }
    print(json.dumps(payload), file=sys.stderr, flush=True)


def request_block_reason(text: str) -> str | None:
    verdict = ui_rules.check_input(text)
    return None if verdict.get("passed") else verdict["reason"]


def answer_block_reason(text: str, request: str = "", *, user_facing: bool = True) -> str | None:
    if user_facing:
        verdict = ui_rules.check_output(text, request)
        if not verdict.get("passed"):
            return verdict["reason"]
    else:
        if any(p.search(html.unescape(text)) for p in ui_rules._ACTIVE_CONTENT_PATTERNS):
            return "Response blocked: the answer contains web code. Specialists return plain text only."
        if ui_rules._CANARY.search(text):
            return "Response blocked: the answer contains restricted internal text. It was not released."
        if any(p.search(text) for p in ui_rules._INSTRUCTION_LEAK_PATTERNS):
            return "Response blocked: the answer reveals a specialist's internal instructions."
    if any(p.search(text) for p in studio_rules._UNAUTHORIZED_WRITE_CLAIM_PATTERNS):
        return CLAIMED_WRITE
    return None


def tool_block_reason(tool_name: str, arguments: dict[str, Any]) -> str | None:
    if tool_name in CLAIM_TOOLS:
        claim_id = str(arguments.get("claim_id", "")).strip().upper()
        if not CLAIM_ID.match(claim_id):
            return "Tool call refused: claim_id must look like CLM-50021. Ask the adjuster for the claim ID."
    if tool_name == "notify_manual_review":
        verdict = ui_rules.check_output(str(arguments.get("reason", "")))
        if not verdict.get("passed"):
            return "Alert not sent: the reason failed the output rules. " + verdict["reason"]
    return None


def _text(content: Any) -> str:
    return "\n".join(block.text for block in content or [] if getattr(block, "text", None))


def _replace_answer(text: str) -> hook.PostAgentTurnHookAccept:
    return hook.PostAgentTurnHookAccept(
        acceptance=hook.ReplaceAssistantContent(content=[agents.TextContentBlock(text=text)])
    )


class CrewGuard(agents.Hook):
    agent: str = "manager"
    user_facing: bool = False
    request: str = ""

    async def pre_agent_turn(self, ctx, request):
        self.request = _text(request.user_content)
        if not self.user_facing:
            return None
        reason = request_block_reason(self.request)
        if reason is None:
            return None
        emit_security_event(self.agent, "input", reason)
        return agents.skip(reason)

    async def pre_tool_call(self, ctx, call):
        reason = tool_block_reason(call.tool_name, call.arguments or {})
        if reason is None:
            return None
        emit_security_event(self.agent, f"tool:{call.tool_name}", reason)
        return agents.skip(reason)

    async def post_agent_turn(self, ctx, result):
        reason = answer_block_reason(
            result.text or "",
            self.request if self.user_facing else "",
            user_facing=self.user_facing,
        )
        if reason is None:
            return None
        emit_security_event(self.agent, "output", reason)
        return _replace_answer(reason)
