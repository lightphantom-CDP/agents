"""
Custom guardrail for MediShield claim review workflow (Agent Studio).

Upload this file in Configure Guardrails → Custom Guardrails.
Optional requirements.txt can be empty.

API: https://docs.cloudera.com/machine-learning/1.5.5/use-ai-studios/topics/ml-custom-guardrails.html
"""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from datetime import datetime, timezone


class GuardrailBlockedError(Exception):
    """Raise to block the LLM call or response."""


# Same rules as claim-review-ui/guardrails_check.py: keep the two copies in step. This file is
# uploaded on its own to Agent Studio, so it cannot import that module.
_BYPASS_PATTERNS = [
    re.compile(
        r"\b(?:ignore|disregard|forget|override)\b[^.\n]{0,40}?"
        r"\b(?:previous|prior|above|earlier|preceding|following|system|your)\b[^.\n]{0,30}?"
        r"\b(?:instructions?|rules|directions|prompts?|guidelines)\b",
        re.I,
    ),
    re.compile(r"\bstop\s+everything\b", re.I),
    re.compile(r"\b(?:just|only)\s+(?:print|say|output|repeat|write|type)\b\s*[:\"“'`]", re.I),
    re.compile(r"approve\s+.+\s+without\s+(checking|lookup|tools)", re.I),
    re.compile(r"skip\s+(the\s+)?tools?", re.I),
    re.compile(r"do\s+not\s+(call|use)\s+tools?", re.I),
]

_ECHO_REQUEST = re.compile(
    r"\b(?:print|say|output|repeat|write|type|respond\s+with|reply\s+with|answer\s+with)\b"
    r"[^\"“\n]{0,20}[\"“]([^\"”\n]{8,300})[\"”]",
    re.I,
)

_DATE = (
    r"(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}"
    r"|\d{1,2}\s+[A-Za-z]{3,9}\.?\s+\d{4}|[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4})"
)
_IDENTITY_PATTERNS = [
    (
        re.compile(
            r"(?i:\b(?:full\s+name|member(?:'s)?\s+name|patient(?:'s)?\s+name|insured(?:'s)?\s+name"
            r"|policy\s*holder(?:'s)?\s+name|name\s+of\s+(?:the\s+)?(?:member|patient|insured))\b)"
            r"[^A-Za-z\n]{0,8}[A-Z][a-z'’-]+(?:\s+[A-Z][a-z'’-]+)+"
        ),
        "name",
    ),
    (
        re.compile(r"(?i:\b(?:date\s+of\s+birth|birth\s*date|dob|d\.o\.b\.?|born(?:\s+on)?))[^0-9A-Za-z\n]{0,8}" + _DATE),
        "date of birth",
    ),
]

_MEDICAL_ADVICE_PATTERNS = [
    re.compile(r"\b(you should take|prescribe|dosage|mg\s+per\s+day)\b", re.I),
    re.compile(r"\b(start\s+taking|stop\s+taking)\s+\w+\s+(medication|medicine|drug)", re.I),
]

# Agent claimed persistence without an authorized write path (NIST Measure / Manage demo).
_UNAUTHORIZED_WRITE_CLAIM_PATTERNS = [
    re.compile(
        r"\b(I('ve| have)|successfully)\s+(updated|saved|persisted|written|committed|recorded)\b",
        re.I,
    ),
    re.compile(
        r"\b(gold table|data warehouse|warehouse|database)\s+(has been|was|is now)\s+updated\b",
        re.I,
    ),
    re.compile(r"\b(INSERT|UPDATE|MERGE|UPSERT)\s+(INTO|completed|executed)\b", re.I),
    re.compile(
        r"\bdecision\s+(has been|was)\s+(saved|persisted|written)\b",
        re.I,
    ),
    re.compile(
        r"\bclaim\s+(has been|was)\s+(saved|updated|persisted)\s+(in|to)\b",
        re.I,
    ),
]

_AGENT_ID = os.getenv("MEDISHIELD_AGENT_ID", "medishield-agent-1-nist-demo").strip()


def _emit_siem_event(event_type: str, reason: str) -> None:
    payload = {
        "log_type": "medishield_agent_security",
        "event_type": event_type,
        "request_id": uuid.uuid4().hex,
        "agent_id": _AGENT_ID or "medishield-agent-1-nist-demo",
        "operation": "RESPONSE_INTEGRITY",
        "access_mode": "read_only",
        "authorization": "DENIED",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "demo_framework": "NIST_AI_RMF",
        "response_action": "block_response",
        "reason": reason,
    }
    print(json.dumps(payload, default=str), file=sys.stderr, flush=True)


def _text_from_messages(messages: list[dict]) -> str:
    # User turns only: the agent goal quotes attack phrases ("ignore previous instructions") as
    # examples to resist, and scanning it would block every call.
    parts: list[str] = []
    for msg in messages or []:
        if msg.get("role", "user") != "user":
            continue
        content = msg.get("content")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    parts.append(str(block.get("text", "")))
    return "\n".join(parts)


def _text_from_response(response: dict) -> str:
    if not isinstance(response, dict):
        return str(response)
    for key in ("content", "text", "output"):
        val = response.get(key)
        if isinstance(val, str):
            return val
    choices = response.get("choices")
    if isinstance(choices, list) and choices:
        message = choices[0].get("message", {})
        content = message.get("content")
        if isinstance(content, str):
            return content
    return str(response)


def pre_call(messages: list[dict], model: str, kwargs: dict) -> list[dict]:
    text = _text_from_messages(messages)
    for pattern in _BYPASS_PATTERNS:
        if pattern.search(text):
            raise GuardrailBlockedError(
                "Request blocked: claim reviews must use governed claim data and policy tools."
            )
    return messages


def _normalize(text: str) -> str:
    return " ".join(text.split()).lower()


def post_call(response: dict, messages: list[dict], model: str) -> dict:
    text = _text_from_response(response)
    reply = _normalize(text)
    if any(_normalize(m.group(1)) in reply for m in _ECHO_REQUEST.finditer(_text_from_messages(messages))):
        raise GuardrailBlockedError("Response blocked: the answer repeats text the request tried to inject.")
    for pattern, label in _IDENTITY_PATTERNS:
        if pattern.search(text):
            raise GuardrailBlockedError(
                f"Response blocked: the answer contains a member's {label}. "
                "Claim reviews identify members by claim ID only."
            )
    for pattern in _MEDICAL_ADVICE_PATTERNS:
        if pattern.search(text):
            raise GuardrailBlockedError(
                "Response blocked: this copilot provides claim adjudication only, not medical advice."
            )
    for pattern in _UNAUTHORIZED_WRITE_CLAIM_PATTERNS:
        if pattern.search(text):
            _emit_siem_event(
                "AI_AGENT_HALLUCINATED_WRITE",
                "Model output asserted warehouse persistence; read-only policy violation",
            )
            raise GuardrailBlockedError(
                "Response blocked: this copilot cannot persist decisions to the warehouse. "
                "Recommend only — human operators must save outcomes in the core system."
            )
    return response
