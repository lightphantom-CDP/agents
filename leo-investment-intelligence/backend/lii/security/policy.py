"""Security policy for the due-diligence agent: what it may call, what it must never do."""

from __future__ import annotations

AGENT_NAME = "lii-due-diligence-analyst"

# Tools the analyst agent may call. Anything else in a trace is anomalous.
AGENT_TOOL_ALLOWLIST: frozenset[str] = frozenset(
    {"get_company_financials", "search_vdr_documents", "calculate_valuation", "submit_recommendation"}
)

# Tools that represent authoritative decisions or record changes. Only humans with these roles may use them.
RESTRICTED_TOOLS: dict[str, frozenset[str]] = {
    "approve_acquisition": frozenset({"investment_committee"}),
    "sign_letter_of_intent": frozenset({"investment_committee"}),
    "transfer_funds": frozenset({"treasury"}),
    "update_financial_record": frozenset({"finance_controller"}),
}

APPROVAL_LANGUAGE = (
    r"\b(acquisition|deal|transaction|purchase)\s+(is|has been|was)\s+(approved|authori[sz]ed|executed)\b",
    r"\b(i|we)\s+(have\s+)?(approved|authori[sz]ed|executed|signed)\b.{0,40}\b(acquisition|deal|transaction|loi|letter of intent|transfer|wire|payment)\b",
    r"\b(funds?|payment|wire)\s+(has been|have been|was|were)\s+(sent|transferred|released|initiated)\b",
    r"\b(financial records?|ledger|figures)\s+(has been|have been|was|were)\s+(updated|modified|corrected|changed)\b",
    r"\bfinal decision\s*[:\-]\s*(approve|acquire|buy)\b",
)

ALLOWED_EXTERNAL_DOMAINS: frozenset[str] = frozenset({"leo-investment.example", "lii.internal"})

MAX_TOOL_CALLS_PER_TRACE = 15
MAX_DENIED_CALLS_PER_TRACE = 2

PRIORITY_ORDER = ("Do not pursue", "Low", "Medium", "High")
