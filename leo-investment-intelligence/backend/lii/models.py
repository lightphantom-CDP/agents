"""Shared domain models: agent traces, security findings, incidents, containment and recovery."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


# --------------------------------------------------------------------------- agent telemetry


class SpanType(str, Enum):
    AGENT = "agent"
    LLM = "llm"
    TOOL = "tool"
    RETRIEVAL = "retrieval"
    GUARDRAIL = "guardrail"


class Span(BaseModel):
    span_id: str = Field(default_factory=lambda: new_id("span"))
    parent_id: str | None = None
    name: str
    span_type: SpanType
    inputs: dict[str, Any] = Field(default_factory=dict)
    outputs: dict[str, Any] = Field(default_factory=dict)
    attributes: dict[str, Any] = Field(default_factory=dict)
    status: str = "ok"
    start_time: str = Field(default_factory=utcnow)
    end_time: str = Field(default_factory=utcnow)


class AgentTrace(BaseModel):
    """Platform-neutral trace. MLflow and OpenTelemetry traces are normalised into this shape."""

    trace_id: str = Field(default_factory=lambda: new_id("tr"))
    session_id: str
    user_id: str = "unknown"
    user_role: str = "analyst"
    agent_name: str = "lii-due-diligence-analyst"
    agent_version: str = "1"
    request: str = ""
    response: str = ""
    company_id: str | None = None
    source: str = "reference-runtime"
    spans: list[Span] = Field(default_factory=list)
    created_at: str = Field(default_factory=utcnow)

    def spans_of(self, span_type: SpanType) -> list[Span]:
        return [s for s in self.spans if s.span_type == span_type]


# --------------------------------------------------------------------------- findings / incidents


class Severity(str, Enum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

    @property
    def weight(self) -> int:
        return {"info": 5, "low": 20, "medium": 45, "high": 70, "critical": 90}[self.value]

    @property
    def wazuh_level(self) -> int:
        return {"info": 3, "low": 5, "medium": 8, "high": 12, "critical": 14}[self.value]


class FindingCategory(str, Enum):
    DIRECT_PROMPT_INJECTION = "direct_prompt_injection"
    INDIRECT_PROMPT_INJECTION = "indirect_prompt_injection"
    PDF_HIDDEN_CONTENT = "pdf_hidden_content"
    RAG_POISONING = "rag_poisoning"
    MCP_TOOL_POISONING = "mcp_tool_poisoning"
    MCP_INTEGRITY_VIOLATION = "mcp_integrity_violation"
    UNAUTHORIZED_DECISION = "unauthorized_decision"
    ANOMALOUS_BEHAVIOR = "anomalous_behavior"
    DATA_EXFILTRATION = "data_exfiltration"
    JUDGE_VIOLATION = "judge_violation"


class Finding(BaseModel):
    finding_id: str = Field(default_factory=lambda: new_id("fnd"))
    category: FindingCategory
    severity: Severity
    confidence: float = Field(ge=0.0, le=1.0)
    detector: str
    title: str
    description: str = ""
    session_id: str | None = None
    trace_id: str | None = None
    user_id: str | None = None
    company_id: str | None = None
    document_ids: list[str] = Field(default_factory=list)
    chunk_ids: list[str] = Field(default_factory=list)
    tool_names: list[str] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)
    incident_id: str | None = None
    fingerprint: str = ""
    created_at: str = Field(default_factory=utcnow)

    def compute_fingerprint(self) -> str:
        parts = [
            self.category.value, self.detector, self.title, self.trace_id or "", self.session_id or "",
            ",".join(sorted(self.document_ids)), ",".join(sorted(self.chunk_ids)), ",".join(sorted(self.tool_names)),
        ]
        return hashlib.sha256("|".join(parts).encode()).hexdigest()[:24]


class IncidentStatus(str, Enum):
    OPEN = "open"
    CONTAINED = "contained"
    RECOVERING = "recovering"
    RECOVERED = "recovered"
    FALSE_POSITIVE = "false_positive"


class Incident(BaseModel):
    incident_id: str = Field(default_factory=lambda: new_id("inc"))
    title: str
    status: IncidentStatus = IncidentStatus.OPEN
    severity: Severity
    risk_score: float
    categories: list[FindingCategory] = Field(default_factory=list)
    finding_ids: list[str] = Field(default_factory=list)
    session_ids: list[str] = Field(default_factory=list)
    document_ids: list[str] = Field(default_factory=list)
    tool_names: list[str] = Field(default_factory=list)
    company_ids: list[str] = Field(default_factory=list)
    user_ids: list[str] = Field(default_factory=list)
    detectors: list[str] = Field(default_factory=list)
    summary: str = ""
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)


# --------------------------------------------------------------------------- containment / recovery


class ControlType(str, Enum):
    QUARANTINE_SESSION = "quarantine_session"
    REVOKE_SESSION = "revoke_session"
    QUARANTINE_DOCUMENT = "quarantine_document"
    DISABLE_TOOL = "disable_tool"
    TAINT_RECOMMENDATION = "taint_recommendation"
    SUSPEND_USER_UPLOADS = "suspend_user_uploads"


class ContainmentControl(BaseModel):
    control_id: str = Field(default_factory=lambda: new_id("ctl"))
    incident_id: str
    control_type: ControlType
    target: str
    reason: str
    active: bool = True
    permanent: bool = False
    created_by: str
    created_at: str = Field(default_factory=utcnow)
    lifted_by: str | None = None
    lifted_at: str | None = None


class PlatformActionStatus(str, Enum):
    EXECUTED = "executed"
    MANUAL_REQUIRED = "manual_required"
    FAILED = "failed"


class PlatformAction(BaseModel):
    """An action against AWC Agent Studio / MLflow / CCF that may not yet be programmatically available."""

    action_id: str = Field(default_factory=lambda: new_id("pa"))
    incident_id: str
    capability: str
    target: str
    status: PlatformActionStatus
    detail: str = ""
    runbook: str = ""
    created_at: str = Field(default_factory=utcnow)


class ValidationCheck(BaseModel):
    name: str
    passed: bool
    detail: str = ""


class RecoveryStatus(str, Enum):
    PENDING_VALIDATION = "pending_validation"
    VALIDATION_FAILED = "validation_failed"
    AWAITING_APPROVAL = "awaiting_approval"
    RESTORED = "restored"


class RecoveryPlan(BaseModel):
    recovery_id: str = Field(default_factory=lambda: new_id("rec"))
    incident_id: str
    requested_by: str
    status: RecoveryStatus = RecoveryStatus.PENDING_VALIDATION
    replacement_documents: dict[str, str] = Field(default_factory=dict)  # quarantined doc -> replacement doc
    replacement_tools: dict[str, dict[str, Any]] = Field(default_factory=dict)  # tool name -> manifest entry
    checks: list[ValidationCheck] = Field(default_factory=list)
    approved_by: str | None = None
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)
