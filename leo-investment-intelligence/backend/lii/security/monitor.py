"""Continuous monitoring pipeline.

trace / ingest event / catalog snapshot / judge feedback
    -> detectors -> de-duplicated findings -> correlation -> incidents
    -> SIEM (Wazuh) + audit ledger + MLflow assessments
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Sequence

from ..audit.ledger import AuditLedger
from ..audit.nist import refs_for
from ..db import Database
from ..models import AgentTrace, Finding, Incident, Severity
from ..siem.wazuh import WazuhForwarder
from .correlation import Correlator
from .detectors.context import DetectionContext
from .detectors.trace_detectors import DEFAULT_DETECTORS, TraceDetector

log = logging.getLogger(__name__)

SIEM_MIN_SEVERITY = Severity.LOW


@dataclass
class MonitorResult:
    findings: list[Finding] = field(default_factory=list)
    new_incidents: list[Incident] = field(default_factory=list)
    updated_incidents: list[Incident] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "findings": [f.model_dump(mode="json") for f in self.findings],
            "new_incidents": [i.model_dump(mode="json") for i in self.new_incidents],
            "updated_incidents": [i.model_dump(mode="json") for i in self.updated_incidents],
        }


def finding_siem_payload(f: Finding) -> dict[str, Any]:
    return {
        "finding_id": f.finding_id,
        "category": f.category.value,
        "title": f.title,
        "detector": f.detector,
        "confidence": f.confidence,
        "session_id": f.session_id,
        "trace_id": f.trace_id,
        "user_id": f.user_id,
        "company_id": f.company_id,
        "document_ids": f.document_ids,
        "tool_names": f.tool_names,
        "incident_id": f.incident_id,
    }


def incident_siem_payload(i: Incident) -> dict[str, Any]:
    return {
        "incident_id": i.incident_id,
        "title": i.title,
        "status": i.status.value,
        "risk_score": i.risk_score,
        "categories": [c.value for c in i.categories],
        "session_ids": i.session_ids,
        "document_ids": i.document_ids,
        "tool_names": i.tool_names,
        "company_ids": i.company_ids,
        "finding_count": len(i.finding_ids),
    }


class SecurityMonitor:
    def __init__(self, db: Database, ctx: DetectionContext, correlator: Correlator, siem: WazuhForwarder,
                 audit: AuditLedger, mlflow: Any = None, otel: Any = None,
                 detectors: Sequence[TraceDetector] = DEFAULT_DETECTORS):
        self.db = db
        self.ctx = ctx
        self.correlator = correlator
        self.siem = siem
        self.audit = audit
        self.mlflow = mlflow
        self.otel = otel
        self.detectors = detectors

    def detect(self, trace: AgentTrace) -> list[Finding]:
        """Run detectors without persisting anything (used by the recovery regression gate)."""
        findings: list[Finding] = []
        for det in self.detectors:
            try:
                findings.extend(det.evaluate(trace, self.ctx))
            except Exception:  # a broken detector must not blind the others
                log.exception("Detector %s failed on trace %s", det.name, trace.trace_id)
        return findings

    def evaluate_trace(self, trace: AgentTrace) -> MonitorResult:
        self.db.put("traces", trace.trace_id, trace)
        findings = self.detect(trace)
        self.audit.record("monitor", "trace.monitored", trace.trace_id, {
            "session_id": trace.session_id, "source": trace.source, "spans": len(trace.spans),
            "detectors": [d.name for d in self.detectors], "raw_findings": len(findings),
        })
        result = self.ingest_findings(findings)
        if self.mlflow is not None:
            self.mlflow.log_assessments(trace, result.findings)
        if self.otel is not None:
            self.otel.export(trace, result.findings)
        return result

    def ingest_findings(self, findings: list[Finding], actor: str = "monitor") -> MonitorResult:
        known = {f.get("fingerprint") for f in self.db.all("findings")}
        fresh: list[Finding] = []
        for f in findings:
            f.fingerprint = f.compute_fingerprint()
            if f.fingerprint in known:
                continue
            known.add(f.fingerprint)
            self.db.put("findings", f.finding_id, f)
            fresh.append(f)
            self.audit.record(actor, "finding.raised", f.finding_id, {
                "category": f.category.value, "severity": f.severity.value, "detector": f.detector,
                "session_id": f.session_id, "documents": f.document_ids, "tools": f.tool_names,
            })

        new, updated = self.correlator.correlate() if fresh else ([], [])
        fresh = [self.db.get_model("findings", f.finding_id, Finding) or f for f in fresh]

        for f in fresh:
            if f.severity.weight >= SIEM_MIN_SEVERITY.weight:
                self._siem("finding", f.severity.value, finding_siem_payload(f), "finding.raised", f.finding_id)
        for inc in new:
            self.audit.record("correlator", "incident.declared", inc.incident_id, {
                "risk_score": inc.risk_score, "severity": inc.severity.value, "findings": inc.finding_ids,
                "sessions": inc.session_ids, "documents": inc.document_ids, "tools": inc.tool_names,
            })
            self._siem("incident_declared", inc.severity.value, incident_siem_payload(inc), "incident.declared", inc.incident_id)
        for inc in updated:
            self._siem("incident_updated", inc.severity.value, incident_siem_payload(inc), "incident.declared", inc.incident_id)
        return MonitorResult(fresh, new, updated)

    def _siem(self, event_type: str, severity: str, payload: dict[str, Any], action: str, subject: str) -> None:
        record = self.siem.emit(event_type, severity, payload, nist=refs_for(action))
        self.audit.record("siem-forwarder", "siem.delivered", subject, {
            "event_id": record["id"], "event_type": event_type, "delivered": record["delivered"],
            "transports": [d["transport"] for d in record["deliveries"]],
        })
