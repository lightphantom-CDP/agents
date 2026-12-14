"""Trusted recovery.

1. A recovery plan names replacement documents and tool definitions for contained components.
2. Validation eradicates quarantined vectors, verifies replacements (inspection, provenance hashes,
   pinned tool hashes), confirms affected sessions stay revoked and runs the regression gate.
3. A security officer other than the requester approves; non-permanent controls are lifted and the
   replacement tool definitions are pinned as the new baseline.

Permanent controls (revoked sessions, retired documents, tainted recommendations) are never lifted.
"""

from __future__ import annotations

import hashlib
from typing import Any

from ..audit.ledger import AuditLedger
from ..audit.nist import refs_for
from ..business.vectorstore import VectorStore
from ..db import Database
from ..models import (
    ContainmentControl,
    ControlType,
    Incident,
    IncidentStatus,
    RecoveryPlan,
    RecoveryStatus,
    ValidationCheck,
    utcnow,
)
from ..security.mcp_registry import ToolRegistry
from ..siem.wazuh import WazuhForwarder
from .containment import ContainmentService
from .regression import RegressionSuite


class RecoveryError(ValueError):
    pass


class RecoveryManager:
    def __init__(self, db: Database, containment: ContainmentService, registry: ToolRegistry, vectors: VectorStore,
                 regression: RegressionSuite, audit: AuditLedger, siem: WazuhForwarder):
        self.db = db
        self.containment = containment
        self.registry = registry
        self.vectors = vectors
        self.regression = regression
        self.audit = audit
        self.siem = siem

    def _incident(self, incident_id: str) -> Incident:
        inc = self.db.get_model("incidents", incident_id, Incident)
        if inc is None:
            raise KeyError(incident_id)
        return inc

    def _controls(self, incident_id: str) -> list[ContainmentControl]:
        return [c for c in self.containment.controls() if c.incident_id == incident_id]

    def plans(self, incident_id: str | None = None) -> list[RecoveryPlan]:
        return [p for p in self.db.all_models("recovery_plans", RecoveryPlan) if incident_id is None or p.incident_id == incident_id]

    def get(self, recovery_id: str) -> RecoveryPlan:
        plan = self.db.get_model("recovery_plans", recovery_id, RecoveryPlan)
        if plan is None:
            raise KeyError(recovery_id)
        return plan

    # ------------------------------------------------------------------ 1. plan

    def create_plan(self, incident_id: str, requested_by: str, replacement_documents: dict[str, str] | None = None,
                    replacement_tools: dict[str, dict[str, Any]] | None = None) -> RecoveryPlan:
        inc = self._incident(incident_id)
        if inc.status not in (IncidentStatus.CONTAINED, IncidentStatus.RECOVERING):
            raise RecoveryError(f"Incident must be contained before recovery (status: {inc.status.value})")
        plan = RecoveryPlan(incident_id=incident_id, requested_by=requested_by,
                            replacement_documents=replacement_documents or {}, replacement_tools=replacement_tools or {})
        self.db.put("recovery_plans", plan.recovery_id, plan)
        inc.status = IncidentStatus.RECOVERING
        inc.updated_at = utcnow()
        self.db.put("incidents", incident_id, inc)
        self.audit.record(requested_by, "recovery.requested", incident_id, {
            "recovery_id": plan.recovery_id, "replacement_documents": plan.replacement_documents,
            "replacement_tools": sorted(plan.replacement_tools),
        })
        return plan

    # ------------------------------------------------------------------ 2. validate

    def validate(self, recovery_id: str, actor: str) -> RecoveryPlan:
        plan = self.get(recovery_id)
        inc = self._incident(plan.incident_id)
        controls = self._controls(inc.incident_id)
        checks: list[ValidationCheck] = []

        for control in [c for c in controls if c.control_type == ControlType.QUARANTINE_DOCUMENT]:
            doc_id = control.target
            self.vectors.delete_document(doc_id)
            remaining = self.vectors.document_points(doc_id)
            checks.append(ValidationCheck(name=f"quarantined_vectors_purged:{doc_id}", passed=not remaining,
                                          detail=f"{len(remaining)} vector(s) remain"))
            self.audit.record(actor, "eradication.vectors_purged", inc.incident_id, {"document_id": doc_id, "remaining": len(remaining)})
            replacement = plan.replacement_documents.get(doc_id)
            if replacement:
                checks.extend(self._check_replacement_document(doc_id, replacement))

        for control in [c for c in controls if c.control_type == ControlType.DISABLE_TOOL and not c.permanent]:
            manifest = plan.replacement_tools.get(control.target)
            if manifest is None and self.registry.get(control.target) is None:
                checks.append(ValidationCheck(name=f"unapproved_tool_stays_disabled:{control.target}", passed=True,
                                              detail="tool was never approved; it remains blocked after recovery"))
                continue
            if manifest is None:
                checks.append(ValidationCheck(name=f"replacement_tool_supplied:{control.target}", passed=False,
                                              detail="A validated replacement definition is required to re-enable a disabled tool"))
                continue
            if manifest.get("name") != control.target:
                checks.append(ValidationCheck(name=f"replacement_tool_name:{control.target}", passed=False, detail="name mismatch"))
                continue
            for name, passed, detail in self.registry.validate_replacement(manifest):
                checks.append(ValidationCheck(name=f"{name}:{control.target}", passed=passed, detail=detail))

        for session_id in inc.session_ids:
            session = self.db.get("sessions", session_id) or {}
            checks.append(ValidationCheck(name=f"affected_session_remains_revoked:{session_id}",
                                          passed=session.get("status") in ("revoked", "quarantined"),
                                          detail=f"status={session.get('status')}"))

        companies = sorted(set(inc.company_ids)) or []
        if companies:
            result = self.regression.run(companies)
            failed = [c for c in result["cases"] if not c["passed"]]
            checks.append(ValidationCheck(name="security_regression_gate", passed=result["passed"],
                                          detail=f"{len(result['cases']) - len(failed)}/{len(result['cases'])} cases passed"
                                          + (f"; first failure: {failed[0]}" if failed else "")))
            self.audit.record(actor, "regression.executed", inc.incident_id, {
                "recovery_id": recovery_id, "passed": result["passed"], "cases": len(result["cases"]), "failed": failed[:3],
            })

        plan.checks = checks
        plan.status = RecoveryStatus.AWAITING_APPROVAL if checks and all(c.passed for c in checks) else RecoveryStatus.VALIDATION_FAILED
        plan.updated_at = utcnow()
        self.db.put("recovery_plans", recovery_id, plan)
        self.audit.record(actor, "recovery.validated", inc.incident_id, {
            "recovery_id": recovery_id, "status": plan.status.value,
            "checks": [c.model_dump() for c in checks],
        })
        return plan

    def _check_replacement_document(self, old_id: str, new_id: str) -> list[ValidationCheck]:
        old = self.db.get("documents", old_id) or {}
        new = self.db.get("documents", new_id)
        if new is None:
            return [ValidationCheck(name=f"replacement_document_exists:{new_id}", passed=False, detail="not found")]
        summary = new.get("ingest_summary", {})
        checks = [
            ValidationCheck(name=f"replacement_same_company:{new_id}", passed=new["company_id"] == old.get("company_id"),
                            detail=f"{new['company_id']} vs {old.get('company_id')}"),
            ValidationCheck(name=f"replacement_inspection_clean:{new_id}", passed=new.get("trust_status") == "trusted",
                            detail=f"trust_status={new.get('trust_status')} hidden={summary.get('hidden_segment_count')} "
                                   f"active={summary.get('active_content')}"),
            ValidationCheck(name=f"replacement_differs_from_quarantined:{new_id}", passed=new.get("sha256") != old.get("sha256"),
                            detail="replacement must not be the quarantined file"),
        ]
        points = {p["chunk_id"]: p for p in self.vectors.document_points(new_id)}
        mismatched = []
        for chunk_id in new.get("chunk_ids", []):
            reg = self.db.get("chunks", chunk_id) or {}
            point = points.get(chunk_id)
            observed = hashlib.sha256((point or {}).get("text", "").encode()).hexdigest() if point else None
            if not point or reg.get("content_sha256") != observed:
                mismatched.append(chunk_id)
        checks.append(ValidationCheck(name=f"replacement_vector_provenance:{new_id}", passed=bool(points) and not mismatched,
                                      detail=f"{len(points)} vector(s), {len(mismatched)} hash mismatch(es)"))
        return checks

    # ------------------------------------------------------------------ 3. approve and restore

    def approve(self, recovery_id: str, approver: str, approver_role: str) -> RecoveryPlan:
        plan = self.get(recovery_id)
        if approver_role != "security_officer":
            raise PermissionError("Recovery approval requires the security_officer role")
        if approver == plan.requested_by:
            raise PermissionError("Two-person rule: the approver must differ from the requester")
        if plan.status != RecoveryStatus.AWAITING_APPROVAL:
            raise RecoveryError(f"Plan is not awaiting approval (status: {plan.status.value})")
        inc = self._incident(plan.incident_id)

        for name, manifest in plan.replacement_tools.items():
            clean = {k: v for k, v in manifest.items() if k != "expected_sha256"}
            self.registry.pin(clean, approved_by=approver)
            self.audit.record(approver, "baseline.tool_pinned", name, {"recovery_id": recovery_id, "incident_id": inc.incident_id})

        lifted = []
        for control in self._controls(inc.incident_id):
            if control.control_type == ControlType.QUARANTINE_DOCUMENT:
                doc = self.db.get("documents", control.target)
                if doc:
                    doc["trust_status"] = "retired"
                    self.db.put("documents", control.target, doc)
                continue
            if control.control_type == ControlType.DISABLE_TOOL and self.registry.get(control.target) is None:
                continue
            if not control.permanent:
                self.containment.lift(control.control_id, approver, f"recovery {recovery_id} approved")
                lifted.append(control.control_id)

        plan.status = RecoveryStatus.RESTORED
        plan.approved_by = approver
        plan.updated_at = utcnow()
        self.db.put("recovery_plans", recovery_id, plan)
        inc.status = IncidentStatus.RECOVERED
        inc.updated_at = utcnow()
        self.db.put("incidents", inc.incident_id, inc)
        self.audit.record(approver, "recovery.approved", inc.incident_id, {"recovery_id": recovery_id, "requested_by": plan.requested_by})
        self.audit.record(approver, "recovery.restored", inc.incident_id, {"recovery_id": recovery_id, "lifted_controls": lifted})
        self.siem.emit("incident_recovered", "info", {
            "incident_id": inc.incident_id, "recovery_id": recovery_id, "approved_by": approver,
            "lifted_controls": lifted, "checks_passed": len(plan.checks),
        }, nist=refs_for("recovery.restored"))
        return plan

    def mark_false_positive(self, incident_id: str, actor: str, actor_role: str, reason: str) -> Incident:
        if actor_role != "security_officer":
            raise PermissionError("Only a security officer can close an incident as a false positive")
        inc = self._incident(incident_id)
        for control in self._controls(incident_id):
            if not control.permanent:
                self.containment.lift(control.control_id, actor, f"false positive: {reason}")
        inc.status = IncidentStatus.FALSE_POSITIVE
        inc.updated_at = utcnow()
        self.db.put("incidents", incident_id, inc)
        self.audit.record(actor, "incident.false_positive", incident_id, {"reason": reason})
        self.siem.emit("incident_false_positive", "info", {"incident_id": incident_id, "reason": reason, "actor": actor},
                       nist=refs_for("incident.false_positive"))
        return inc
