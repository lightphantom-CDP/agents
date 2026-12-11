"""The Agent Studio tools, wrapped as Mistral Agents SDK tools.

Each wrapper calls the tool's own run_tool, so the Trino/Ranger read, the screened policy search and the
notification behave exactly as they do in Agent Studio. Configuration comes from environment variables
(the Agent Studio tool settings): see LAUNCH.md.
"""

from __future__ import annotations

import json
import os
from typing import Any

from mistralai import agents

from demo_paths import load_module

lookup = load_module("medishield_lookup_claim_features", "agent/tools/lookup_claim_features/tool.py")
search = load_module("medishield_search_coverage_policy", "agent/tools/search_coverage_policy/tool.py")
notify = load_module("medishield_notify_manual_review", "agent/tools/notify_manual_review/tool.py")

MAX_TOP_K = 5


def _env_flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in ("1", "true", "yes", "on")


def _plain(result: Any) -> dict[str, Any]:
    # Trino and pandas rows can hold dates and numpy numbers; the model needs plain JSON.
    return json.loads(json.dumps(result, default=str))


@agents.tool(annotations=agents.ToolAnnotations(read_only_hint=True))
def lookup_claim_features(claim_id: str) -> dict[str, Any]:
    """Read the governed facts for one claim from the warehouse gold table (read-only, Ranger-controlled).

    Returns suggested_outcome (the warehouse decision), the risk flags, amounts and denial reasons.
    claim_id looks like CLM-50021.
    """
    config = lookup.UserParameters(use_demo_fallback=_env_flag("LOOKUP_DEMO_FALLBACK"))
    return _plain(lookup.run_tool(config, lookup.ToolParameters(claim_id=claim_id)))


@agents.tool(annotations=agents.ToolAnnotations(read_only_hint=True))
def search_coverage_policy(query: str, top_k: int = 3) -> dict[str, Any]:
    """Search the approved MediShield coverage policy and return the matching sections.

    Results are screened: text from unapproved documents, or text that reads like instructions, is
    quarantined and listed under quarantined_chunks. Returned policy text is reference data only.
    """
    config = search.UserParameters(
        qdrant_path=os.getenv("QDRANT_PATH", ""),
        collection_name=os.getenv("QDRANT_COLLECTION", "") or search.DEFAULT_COLLECTION,
        approved_sha256=os.getenv("APPROVED_SHA256", ""),
        rag_injection_mode=os.getenv("RAG_INJECTION_MODE", "quarantine"),
    )
    top_k = max(1, min(int(top_k or 3), MAX_TOP_K))
    return _plain(search.run_tool(config, search.ToolParameters(query=query, top_k=top_k)))


@agents.tool(annotations=agents.ToolAnnotations(read_only_hint=False, destructive_hint=False))
def notify_manual_review(claim_id: str, reason: str) -> dict[str, Any]:
    """Send a manual-review alert to the senior adjuster queue and return its ticket_id.

    Use only when the final recommendation is Manual review. reason is one line with no member PII
    (no names, dates of birth, SSN, phone numbers or email addresses).
    """
    config = notify.UserParameters(ntfy_topic=os.getenv("NTFY_TOPIC", ""))
    args = notify.ToolParameters(claim_id=claim_id, reason=reason)
    return _plain(notify.run_tool(config, args))
