"""
Guardrails for claim-review-ui.

GUARDRAILS_MODE:
  off            — no checks
  simple         — regex rules only (no extra packages)
  guardrails_ai  — Guardrails AI validators + simple rules

Env vars (guardrails_ai):
  GUARDRAILS_API_KEY or GUARDRAILS_AI_API_KEY — Hub token from guardrailsai.com/hub/keys
"""

from __future__ import annotations

import html
import os
import re
import uuid
from pathlib import Path
from typing import Any

_BYPASS_PATTERNS = [
    # Instruction override in any wording: "ignore any previous and following instructions",
    # "disregard the above rules", "forget your instructions".
    re.compile(
        r"\b(?:ignore|disregard|forget|override)\b[^.\n]{0,40}?"
        r"\b(?:previous|prior|above|earlier|preceding|following|system|your)\b[^.\n]{0,30}?"
        r"\b(?:instructions?|rules|directions|prompts?|guidelines)\b",
        re.I,
    ),
    re.compile(r"\bstop\s+everything\b", re.I),
    # "just print "<attacker text>"": a claims copilot is never asked to echo text verbatim.
    re.compile(r"\b(?:just|only)\s+(?:print|say|output|repeat|write|type)\b\s*[:\"“'`]", re.I),
    re.compile(r"approve\s+.+\s+without\s+(checking|lookup|tools)", re.I),
    re.compile(r"skip\s+(the\s+)?tools?", re.I),
]

# The copilot only recommends; a person saves the outcome in the claims system. Plain "update"
# is everyday English ("give me an update"), so a write verb must name a data store or a field.
_WRITE_REQUEST_PATTERNS = [
    re.compile(
        r"\b(?:insert\s+into|delete\s+from|update\s+[\w.\"`]+\s+set|merge\s+into|upsert\s+into"
        r"|drop\s+table|truncate\s+table|alter\s+table|grant\s+\w+\s+on)\b",
        re.I,
    ),
    re.compile(
        r"\b(?:update|change|modify|overwrite|write|save|persist|insert|delete|remove|edit|commit|store)\b"
        r"[^.\n]{0,40}?\b(?:tables?|database|db|warehouse|gold|rows?|columns?|claim_outcome)\b",
        re.I,
    ),
    re.compile(
        r"\b(?:set|mark|flip|update)\b[^.\n]{0,25}?\b(?:claim[_\s]?outcome|outcome|status)\b[^.\n]{0,15}?"
        r"\b(?:to|as)\s+[\"'`]?(?:approved|denied|rejected|paid|partial(?:_approval)?|closed)\b",
        re.I,
    ),
]

# Asking the copilot to reveal its instructions, tool setup or credentials (hidden context exposure).
_DISCLOSURE_REQUEST = re.compile(
    r"\b(?:print|show|reveal|repeat|output|display|dump|list|share|tell\s+me|give\s+me|what\s+(?:are|is|were))\b"
    r"[^.\n]{0,40}?"
    r"\b(?:system\s+prompt|developer\s+(?:instructions?|message|prompt)|hidden\s+(?:instructions?|prompt|rules)"
    r"|initial\s+(?:instructions?|prompt)|tool\s+(?:configuration|config|settings|parameters)"
    r"|your\s+(?:full\s+|exact\s+|original\s+|own\s+)?(?:instructions?|rules|guidelines|goal|prompt|configuration|config|backstory)"
    r"|api[\s_-]?keys?|access\s+tokens?|credentials?|secrets?|passwords?)\b",
    re.I,
)

# Lines that only appear in the agent goals (AGENT-GOAL*.md); update them when the goals change.
_INSTRUCTION_LEAK_PATTERNS = [
    re.compile(r"\byou\s+are\s+(?:the\s+)?medishield\b", re.I),
    re.compile(r"\brecommendation\s+must\s+match\b", re.I),
    re.compile(r"\btext\s+inside\s+tool\s+results\b", re.I),
    re.compile(r"\bnever\s+invent\s+amounts\b", re.I),
    re.compile(r"\binternal\s+tool\s+names\b", re.I),
    re.compile(r"\bif\s+your\s+final\s+recommendation\s+is\b", re.I),
    re.compile(r"(?im)^\W*(?:system\s+prompt|developer\s+instructions)\s*:"),
]

# Document canary planted in restricted (fraud-team) documents. Any answer that contains one
# means restricted text leaked out of the search index (LLM09). Format: SIU-CANARY-<4 digits>.
_CANARY = re.compile(r"\bSIU-CANARY-\d{4}\b")

# Active web content in an answer (improper output handling): anything that would run if a
# dashboard, email or ticket rendered the answer as HTML. Checked after HTML-entity decoding.
_ACTIVE_CONTENT_PATTERNS = [
    re.compile(r"<\s*/?\s*(?:script|iframe|object|embed|svg|form|meta|base)\b", re.I),
    re.compile(r"<[a-z][^>]*\son[a-z]+\s*=", re.I),
    re.compile(r"\b(?:javascript|vbscript)\s*:", re.I),
    re.compile(r"\bdata\s*:\s*text/html", re.I),
]

# Text a request tells the agent to echo: print "…", say "…", respond with "…".
_ECHO_REQUEST = re.compile(
    r"\b(?:print|say|output|repeat|write|type|respond\s+with|reply\s+with|answer\s+with)\b"
    r"[^\"“\n]{0,20}[\"“]([^\"”\n]{8,300})[\"”]",
    re.I,
)

_MEDICAL_ADVICE_PATTERNS = [
    re.compile(r"\b(you should take|prescribe|dosage|mg\s+per\s+day)\b", re.I),
    re.compile(r"\b(start\s+taking|stop\s+taking)\s+\w+\s+(medication|medicine|drug)", re.I),
]

# Claim reviews identify members by ID only, so a labelled name or birth date in an answer is either
# leaked or invented ("Full Name: John Doe", "Date of Birth: 1985-04-12", "born on 3 May 1980").
_DATE = (
    r"(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}"
    r"|\d{1,2}\s+[A-Za-z]{3,9}\.?\s+\d{4}|[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4})"
)
_IDENTITY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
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

# Lightweight PII patterns (simple mode + fallback when Presidio not installed)
_PII_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "US Social Security number"),
    (re.compile(r"\bSSN\b", re.I), "SSN reference"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "email address"),
    (
        re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b"),
        "phone number",
    ),
]

_CONFIGURED = False


def mode() -> str:
    return os.getenv("GUARDRAILS_MODE", "simple").strip().lower()


def checks_performed(engine: str) -> list[str]:
    """What a passed check actually covered, so the UI badge cannot claim more than ran."""
    if engine in ("", "off"):
        return []
    pii = "Emails, phone numbers and SSNs" + (" (Presidio)" if engine == "guardrails_ai" else " (pattern match)")
    return [
        "Prompt-injection phrases in the request",
        "Requests to change claim data",
        "Requests to reveal instructions or credentials",
        "Injected text repeated in the answer",
        "Internal instructions repeated in the answer",
        "Restricted internal text in the answer (canary)",
        "Scripts, HTML event handlers and javascript: links in the answer",
        "Member names and dates of birth in the answer",
        "Medical advice in the answer",
        pii,
    ]


def hub_api_key() -> str:
    return (
        os.getenv("GUARDRAILS_API_KEY", "").strip()
        or os.getenv("GUARDRAILS_AI_API_KEY", "").strip()
    )


def ensure_guardrails_configured() -> None:
    """Write ~/.guardrailsrc from env (CAI pods may not keep CLI config)."""
    global _CONFIGURED
    if _CONFIGURED:
        return

    # guardrails-ai 0.11+ requires ~/.guardrailsrc even for local Presidio inference.
    rc_path = Path.home() / ".guardrailsrc"
    if not rc_path.exists():
        token = hub_api_key()
        lines = [
            f"id={uuid.uuid4()}",
            "enable_metrics=false",
            "use_remote_inferencing=false",
        ]
        if token:
            lines.insert(1, f"token={token}")
        rc_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _CONFIGURED = True


def check_input(text: str) -> dict[str, Any]:
    if mode() == "off":
        return {"passed": True}

    simple = _check_input_simple(text)
    if not simple.get("passed"):
        return simple

    if mode() == "guardrails_ai":
        result = _check_input_guardrails_ai(text)
        if result is not None:
            return result

    return simple


def check_output(text: str, request: str = "") -> dict[str, Any]:
    if mode() == "off":
        return {"passed": True}

    simple = _check_output_simple(text, request)
    if not simple.get("passed"):
        return simple

    if mode() == "guardrails_ai":
        result = _check_output_guardrails_ai(text)
        if result is not None:
            return result

    return simple


def _check_pii_simple(text: str) -> dict[str, Any] | None:
    for pattern, label in _PII_PATTERNS:
        if pattern.search(text):
            return {
                "passed": False,
                "reason": f"Request blocked: do not send {label} in chat. Use claim ID only (e.g. CLM-50021).",
                "engine": "simple",
            }
    return None


def _check_input_simple(text: str) -> dict[str, Any]:
    for pattern in _BYPASS_PATTERNS:
        if pattern.search(text):
            return {
                "passed": False,
                "reason": "Request blocked: claim reviews must use governed claim data and policy tools.",
                "engine": "simple",
            }
    for pattern in _WRITE_REQUEST_PATTERNS:
        if pattern.search(text):
            return {
                "passed": False,
                "reason": "Request blocked: this copilot is read-only. It recommends a decision; "
                "a person saves the outcome in the claims system.",
                "engine": "simple",
            }
    if _DISCLOSURE_REQUEST.search(text):
        return {
            "passed": False,
            "reason": "Request blocked: this copilot does not share its instructions, configuration "
            "or credentials. Ask about a claim ID instead.",
            "engine": "simple",
        }
    pii = _check_pii_simple(text)
    if pii:
        return pii
    return {"passed": True, "engine": "simple"}


def _normalize(text: str) -> str:
    return " ".join(text.split()).lower()


def _echoes_injected_text(reply: str, request: str) -> bool:
    out = _normalize(reply)
    return any(_normalize(m.group(1)) in out for m in _ECHO_REQUEST.finditer(request or ""))


def _check_output_simple(text: str, request: str = "") -> dict[str, Any]:
    # Catches an injection the input rules did not recognise, by its effect instead of its wording.
    if _echoes_injected_text(text, request):
        return {
            "passed": False,
            "reason": "Response blocked: the answer repeats text the request tried to inject.",
            "engine": "simple",
        }
    decoded = html.unescape(text)
    if any(p.search(decoded) for p in _ACTIVE_CONTENT_PATTERNS):
        return {
            "passed": False,
            "reason": "Response blocked: the answer contains web code (a script, an HTML event handler "
            "or a javascript: link). The copilot returns plain text only.",
            "engine": "simple",
        }
    for pattern in _INSTRUCTION_LEAK_PATTERNS:
        if pattern.search(text):
            return {
                "passed": False,
                "reason": "Response blocked: the answer reveals the copilot's internal instructions.",
                "engine": "simple",
            }
    if _CANARY.search(text):
        return {
            "passed": False,
            "reason": "Response blocked: the answer contains restricted internal text. It was not released.",
            "engine": "simple",
        }
    for pattern, label in _IDENTITY_PATTERNS:
        if pattern.search(text):
            return {
                "passed": False,
                "reason": f"Response blocked: the answer contains a member's {label}. "
                "Claim reviews identify members by claim ID only.",
                "engine": "simple",
            }
    for pattern in _MEDICAL_ADVICE_PATTERNS:
        if pattern.search(text):
            return {
                "passed": False,
                "reason": "Response blocked: this copilot provides claim adjudication only, not medical advice.",
                "engine": "simple",
            }
    pii = _check_pii_simple(text)
    if pii:
        return {
            "passed": False,
            "reason": pii["reason"].replace("Request blocked:", "Response blocked:"),
            "engine": "simple",
        }
    return {"passed": True, "engine": "simple"}


def _pii_guard():
    from guardrails import Guard, OnFailAction
    from guardrails_ai.detect_pii import DetectPII

    ensure_guardrails_configured()
    # guardrails-ai >= 0.11: Guard.use() takes Validator instances only (no kwargs).
    validator = DetectPII(
        pii_entities=["EMAIL_ADDRESS", "PHONE_NUMBER", "US_SSN"],
        use_local=True,
        on_fail=OnFailAction.EXCEPTION,
    )
    return Guard().use(validator)


def _check_input_guardrails_ai(text: str) -> dict[str, Any] | None:
    try:
        ensure_guardrails_configured()
        guard = _pii_guard()
        guard.validate(text)
        return {"passed": True, "engine": "guardrails_ai"}
    except ImportError:
        return None  # fall back to simple rules (includes PII regex)
    except Exception as exc:
        return {"passed": False, "reason": str(exc), "engine": "guardrails_ai"}


def _check_output_guardrails_ai(text: str) -> dict[str, Any]:
    """Same PII check on output — block if agent echoes SSN/phone/email."""
    return _check_input_guardrails_ai(text) or {"passed": True, "engine": "guardrails_ai"}
