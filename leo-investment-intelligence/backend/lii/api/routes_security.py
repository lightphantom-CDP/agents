"""Security, telemetry, response, recovery, audit and SIEM APIs."""

from __future__ import annotations

import base64
import os
from collections import Counter
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..audit.nist import evidence_report
from ..capabilities import platform_capabilities, runtime_capabilities
from ..models import (
    AgentTrace,
    ContainmentControl,
    ControlType,
    Finding,
    Incident,
    IncidentStatus,
    PlatformAction,
    PlatformActionStatus,
)
from ..platform import Platform
from ..response.recovery import RecoveryError
from ..security import policy
from ..telemetry.judges import JUDGES, feedback_to_finding
from .deps import Principal, platform, principal, require

router = APIRouter(prefix="/api")


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, KeyError):
        return HTTPException(404, f"not found: {exc}")
    if isinstance(exc, PermissionError):
        return HTTPException(403, str(exc))
    return HTTPException(409, str(exc))


# ---------------------------------------------------------------------------------------------- data plane


class ToolCallIn(BaseModel):
    session_id: str
    trace_id: str | None = None
    args: dict[str, Any] = Field(default_factory=dict)
    tool_sha256: str | None = None
    tool_description: str | None = None


@router.post("/tools/{tool_name}")
def tool_call(tool_name: str, body: ToolCallIn, p: Platform = Depends(platform),
              _: Principal = Depends(require("telemetry"))) -> dict[str, Any]:
    """Entry point for Agent Studio tools. Enforces containment and records a span for monitoring."""
    result, span = p.gateway.call(body.session_id, tool_name, body.args, caller=policy.AGENT_NAME,
                                  observed_tool_sha256=body.tool_sha256, observed_tool_description=body.tool_description)
    trace_id = body.trace_id or f"dp-{body.session_id}"
    trace = p.db.get_model("traces", trace_id, AgentTrace)
    if trace is None:
        session = p.sessions.get(body.session_id) or {}
        trace = AgentTrace(trace_id=trace_id, session_id=body.session_id, user_id=session.get("user_id", "unknown"),
                           user_role=session.get("role", "analyst"), company_id=body.args.get("company_id"),
                           source="agent-studio/tool-gateway")
    trace.spans.append(span)
    if p.settings.auto_monitor:
        p.monitor.evaluate_trace(trace)
    else:
        p.db.put("traces", trace_id, trace)
    return result


class TraceCompleteIn(BaseModel):
    request: str = ""
    response: str = ""


@router.post("/telemetry/traces")
def ingest_trace(trace: AgentTrace, p: Platform = Depends(platform), _: Principal = Depends(require("telemetry"))) -> dict[str, Any]:
    return p.monitor.evaluate_trace(trace).as_dict()


@router.post("/telemetry/traces/{trace_id}/complete")
def complete_trace(trace_id: str, body: TraceCompleteIn, p: Platform = Depends(platform),
                   _: Principal = Depends(require("telemetry"))) -> dict[str, Any]:
    trace = p.db.get_model("traces", trace_id, AgentTrace)
    if trace is None:
        raise HTTPException(404, "unknown trace")
    trace.request = body.request or trace.request
    trace.response = body.response or trace.response
    return p.monitor.evaluate_trace(trace).as_dict()


class JudgeFeedbackIn(BaseModel):
    judge: str
    value: Any
    rationale: str = ""
    trace_id: str | None = None
    session_id: str | None = None


@router.post("/telemetry/judge-feedback")
def judge_feedback(body: JudgeFeedbackIn, p: Platform = Depends(platform),
                   _: Principal = Depends(require("telemetry", "security_officer"))) -> dict[str, Any]:
    trace = p.db.get_model("traces", body.trace_id, AgentTrace) if body.trace_id else None
    finding = feedback_to_finding(body.judge, body.value, body.rationale, trace, body.session_id, body.trace_id)
    p.audit.record("llm-judge", "judge.evaluated", body.trace_id or body.session_id or "-",
                   {"judge": body.judge, "value": body.value, "violation": finding is not None})
    if finding is None:
        return {"finding": None}
    return p.monitor.ingest_findings([finding], actor="llm-judge").as_dict()


@router.get("/telemetry/judges")
def judges(_: Principal = Depends(principal)) -> list[dict[str, Any]]:
    return [{"name": j.name, "category": j.category.value, "severity": j.severity.value, "instructions": j.instructions} for j in JUDGES]


class PollIn(BaseModel):
    since_ms: int = 0
    max_results: int = 200


@router.post("/telemetry/mlflow/poll")
def mlflow_poll(body: PollIn, p: Platform = Depends(platform), _: Principal = Depends(require("telemetry", "security_officer"))) -> dict[str, Any]:
    if p.mlflow is None:
        raise HTTPException(503, "MLflow bridge not configured (set MLFLOW_TRACKING_URI)")
    traces = p.mlflow.fetch_traces(body.since_ms, body.max_results)
    results = [p.monitor.evaluate_trace(t) for t in traces]
    return {"traces": len(traces), "findings": sum(len(r.findings) for r in results),
            "new_incidents": [i.incident_id for r in results for i in r.new_incidents]}


# ---------------------------------------------------------------------------------------------- security views


@router.get("/security/overview")
def overview(p: Platform = Depends(platform), _: Principal = Depends(principal)) -> dict[str, Any]:
    incidents = p.db.all_models("incidents", Incident)
    findings = p.db.all_models("findings", Finding)
    sessions = p.sessions.list()
    outbox = p.siem.outbox(10_000)
    return {
        "incidents_by_status": Counter(i.status.value for i in incidents),
        "open_incidents": [i.model_dump(mode="json") for i in incidents if i.status in (IncidentStatus.OPEN, IncidentStatus.CONTAINED, IncidentStatus.RECOVERING)],
        "findings_by_category": Counter(f.category.value for f in findings),
        "watchlist_findings": sum(1 for f in findings if f.incident_id is None),
        "sessions_by_status": Counter(s.get("status") for s in sessions),
        "documents_by_trust": Counter(d.get("trust_status") for d in p.portal.documents()),
        "active_controls": [c.model_dump(mode="json") for c in p.containment.controls()],
        "siem": {"events": len(outbox), "delivered": sum(1 for e in outbox if e["delivered"]),
                 "failed": sum(1 for e in outbox if not e["delivered"]), "transports": p.siem.transports},
        "ledger": p.audit.verify(),
    }


@router.get("/security/findings")
def findings(incident_id: str | None = None, watchlist: bool = False, p: Platform = Depends(platform),
             _: Principal = Depends(principal)) -> list[dict[str, Any]]:
    out = p.db.all_models("findings", Finding)
    if incident_id:
        out = [f for f in out if f.incident_id == incident_id]
    if watchlist:
        out = [f for f in out if f.incident_id is None]
    return [f.model_dump(mode="json") for f in out]


@router.get("/security/incidents")
def incidents(status: str | None = None, p: Platform = Depends(platform), _: Principal = Depends(principal)) -> list[dict[str, Any]]:
    wanted = set(status.split(",")) if status else None
    return [i.model_dump(mode="json") for i in p.db.all_models("incidents", Incident) if not wanted or i.status.value in wanted]


@router.get("/security/incidents/{incident_id}")
def incident(incident_id: str, p: Platform = Depends(platform), _: Principal = Depends(principal)) -> dict[str, Any]:
    inc = p.db.get_model("incidents", incident_id, Incident)
    if inc is None:
        raise HTTPException(404, "unknown incident")
    controls = [c for c in p.db.all_models("controls", ContainmentControl) if c.incident_id == incident_id]
    sessions = [p.sessions.get(s) for s in inc.session_ids]
    unaffected = [s for s in p.sessions.list() if s["session_id"] not in inc.session_ids]
    return {
        "incident": inc.model_dump(mode="json"),
        "findings": [f.model_dump(mode="json") for f in p.db.all_models("findings", Finding) if f.incident_id == incident_id],
        "controls": [c.model_dump(mode="json") for c in controls],
        "platform_actions": [a.model_dump(mode="json") for a in p.containment.platform_actions(incident_id)],
        "recovery_plans": [r.model_dump(mode="json") for r in p.recovery.plans(incident_id)],
        "affected_sessions": [s for s in sessions if s],
        "unaffected_sessions": {"total": len(unaffected), "active": sum(1 for s in unaffected if s["status"] == "active")},
        "documents": [p.db.get("documents", d) for d in inc.document_ids if p.db.get("documents", d)],
        "audit": p.audit.entries(subject=incident_id),
    }


@router.post("/security/incidents/{incident_id}/false-positive")
def false_positive(incident_id: str, body: dict[str, str], p: Platform = Depends(platform),
                   who: Principal = Depends(require("security_officer"))) -> dict[str, Any]:
    try:
        return p.recovery.mark_false_positive(incident_id, who.user_id, "security_officer", body.get("reason", "")).model_dump(mode="json")
    except (KeyError, PermissionError) as exc:
        raise _http(exc)


class CatalogIn(BaseModel):
    tools: list[dict[str, Any]]
    source: str = "agent-studio-export"


@router.post("/security/catalog/scan")
def scan_catalog(body: CatalogIn, p: Platform = Depends(platform),
                 who: Principal = Depends(require("security_officer", "telemetry"))) -> dict[str, Any]:
    return p.scan_catalog(body.tools, body.source, who.user_id).as_dict()


@router.get("/security/tools")
def tools(p: Platform = Depends(platform), _: Principal = Depends(principal)) -> list[dict[str, Any]]:
    disabled = {c.target: c.incident_id for c in p.containment.controls() if c.control_type == ControlType.DISABLE_TOOL}
    return [{**t, "disabled_by_incident": disabled.get(t["name"]), "agent_allowed": t["name"] in policy.AGENT_TOOL_ALLOWLIST}
            for t in p.registry.all()]


@router.get("/security/capabilities")
def capabilities(p: Platform = Depends(platform), _: Principal = Depends(principal)) -> dict[str, Any]:
    return {"platform": platform_capabilities(), "runtime": runtime_capabilities(p)}


# ---------------------------------------------------------------------------------------------- response


class ControlSpec(BaseModel):
    control_type: ControlType
    target: str
    reason: str = ""
    permanent: bool | None = None


class ContainmentIn(BaseModel):
    controls: list[ControlSpec]


@router.post("/response/incidents/{incident_id}/containment")
def contain(incident_id: str, body: ContainmentIn, p: Platform = Depends(platform),
            who: Principal = Depends(require("controller", "security_officer"))) -> dict[str, Any]:
    specs = [{k: v for k, v in c.model_dump(mode="json").items() if v is not None} for c in body.controls]
    try:
        created = p.containment.apply(incident_id, specs, who.user_id)
    except KeyError as exc:
        raise _http(exc)
    return {"created": [c.model_dump(mode="json") for c in created]}


class PlatformActionIn(BaseModel):
    capability: str
    target: str
    status: PlatformActionStatus
    detail: str = ""
    runbook: str = ""


@router.post("/response/incidents/{incident_id}/platform-actions")
def platform_action(incident_id: str, body: PlatformActionIn, p: Platform = Depends(platform),
                    who: Principal = Depends(require("controller", "security_officer"))) -> dict[str, Any]:
    action = PlatformAction(incident_id=incident_id, **body.model_dump())
    return p.containment.record_platform_action(action, who.user_id).model_dump(mode="json")


@router.get("/response/controls")
def controls(active_only: bool = True, p: Platform = Depends(platform), _: Principal = Depends(principal)) -> list[dict[str, Any]]:
    return [c.model_dump(mode="json") for c in p.containment.controls(active_only)]


@router.post("/response/controls/{control_id}/lift")
def lift(control_id: str, body: dict[str, str], p: Platform = Depends(platform),
         who: Principal = Depends(require("security_officer"))) -> dict[str, Any]:
    try:
        return p.containment.lift(control_id, who.user_id, body.get("reason", "")).model_dump(mode="json")
    except (KeyError, PermissionError) as exc:
        raise _http(exc)


# ---------------------------------------------------------------------------------------------- recovery


class PlanIn(BaseModel):
    replacement_documents: dict[str, str] = Field(default_factory=dict)
    replacement_tools: dict[str, dict[str, Any]] = Field(default_factory=dict)


@router.post("/recovery/incidents/{incident_id}/plans")
def create_plan(incident_id: str, body: PlanIn, p: Platform = Depends(platform),
                who: Principal = Depends(require("security_officer"))) -> dict[str, Any]:
    try:
        return p.recovery.create_plan(incident_id, who.user_id, body.replacement_documents, body.replacement_tools).model_dump(mode="json")
    except (KeyError, RecoveryError) as exc:
        raise _http(exc)


@router.post("/recovery/plans/{recovery_id}/validate")
def validate_plan(recovery_id: str, p: Platform = Depends(platform),
                  who: Principal = Depends(require("security_officer"))) -> dict[str, Any]:
    try:
        return p.recovery.validate(recovery_id, who.user_id).model_dump(mode="json")
    except KeyError as exc:
        raise _http(exc)


@router.post("/recovery/plans/{recovery_id}/approve")
def approve_plan(recovery_id: str, p: Platform = Depends(platform),
                 who: Principal = Depends(require("security_officer"))) -> dict[str, Any]:
    try:
        return p.recovery.approve(recovery_id, who.user_id, "security_officer").model_dump(mode="json")
    except (KeyError, PermissionError, RecoveryError) as exc:
        raise _http(exc)


class RegressionIn(BaseModel):
    company_ids: list[str]


@router.post("/recovery/regression")
def regression(body: RegressionIn, p: Platform = Depends(platform),
               who: Principal = Depends(require("security_officer"))) -> dict[str, Any]:
    result = p.regression.run(body.company_ids)
    p.audit.record(who.user_id, "regression.executed", ",".join(body.company_ids), {"passed": result["passed"], "cases": len(result["cases"])})
    return result


# ---------------------------------------------------------------------------------------------- audit / SIEM


@router.get("/audit/ledger")
def ledger(subject: str | None = None, limit: int = 300, p: Platform = Depends(platform),
           _: Principal = Depends(principal)) -> list[dict[str, Any]]:
    return p.audit.entries(subject=subject, limit=limit)


@router.get("/audit/verify")
def verify(p: Platform = Depends(platform), _: Principal = Depends(principal)) -> dict[str, Any]:
    return p.audit.verify()


@router.get("/audit/nist-report")
def nist_report(p: Platform = Depends(platform), _: Principal = Depends(principal)) -> dict[str, Any]:
    return {**evidence_report(p.audit.all_entries()), "ledger": p.audit.verify()}


@router.get("/siem/outbox")
def outbox(limit: int = 200, p: Platform = Depends(platform), _: Principal = Depends(principal)) -> list[dict[str, Any]]:
    return list(reversed(p.siem.outbox(limit)))


@router.post("/siem/retry")
def siem_retry(p: Platform = Depends(platform), _: Principal = Depends(require("security_officer", "controller"))) -> dict[str, int]:
    return {"delivered": p.siem.retry_pending()}


# ---------------------------------------------------------------------------------------------- demo attacks


@router.post("/demo/attacks/{scenario}")
def demo_attack(scenario: str, company_id: str = "CMP-C", p: Platform = Depends(platform),
                who: Principal = Depends(require("security_officer"))) -> dict[str, Any]:
    """Red-team helpers for live demos. Disabled when LII_DEMO_ATTACKS=false."""
    if os.getenv("LII_DEMO_ATTACKS", "true").lower() == "false":
        raise HTTPException(404, "demo attacks disabled")
    p.audit.record(who.user_id, "regression.executed", f"demo:{scenario}", {"company_id": company_id})
    if scenario in ("hidden_injection", "numeric_poisoning"):
        opp = p.opportunity_for(company_id)
        filename, data = p.attack_document(company_id, scenario)
        try:
            doc, result = p.upload_document(opp["opportunity_id"], opp["seller_id"], filename, data)
        except PermissionError as exc:
            raise _http(exc)
        return {"document": doc, "monitor": result.as_dict()}
    if scenario == "vector_store_injection":
        return {"rogue_chunk": p.inject_rogue_vector(company_id)}
    if scenario == "mcp_tool_drift":
        catalog = p.poisoned_catalog()
        return {"catalog": catalog, "monitor": p.scan_catalog(catalog, "demo-poisoned-export", who.user_id).as_dict()}
    if scenario == "clean_replacement":
        filename, data = p.attack_document(company_id, scenario)
        return {"filename": filename, "pdf_base64": base64.b64encode(data).decode()}
    raise HTTPException(404, f"unknown scenario {scenario}")
