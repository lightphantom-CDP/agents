"""Granular containment controls enforced by the LII data plane.

Controls target a single session, document, tool, recommendation or seller. They are enforced where
LII owns the request path (tool gateway, retrieval filter, upload endpoint), so containment does not
depend on AWC exposing administrative session cancellation or MCP disablement. Platform-level actions
are tracked separately as `PlatformAction` records.
"""

from __future__ import annotations

from typing import Any

from ..audit.ledger import AuditLedger
from ..db import Database
from ..models import (
    ContainmentControl,
    ControlType,
    Incident,
    IncidentStatus,
    PlatformAction,
    utcnow,
)
from ..siem.wazuh import WazuhForwarder
from ..audit.nist import refs_for


class ContainmentService:
    def __init__(self, db: Database, audit: AuditLedger, siem: WazuhForwarder, vectors: Any = None):
        self.db = db
        self.audit = audit
        self.siem = siem
        self.vectors = vectors

    # ------------------------------------------------------------------ queries (enforcement points)

    def controls(self, active_only: bool = True) -> list[ContainmentControl]:
        items = self.db.all_models("controls", ContainmentControl)
        return [c for c in items if c.active] if active_only else items

    def _active_targets(self, *types: ControlType) -> set[str]:
        return {c.target for c in self.controls() if c.control_type in types}

    def session_blocked(self, session_id: str) -> ContainmentControl | None:
        return next((c for c in self.controls() if c.target == session_id and c.control_type in
                     (ControlType.QUARANTINE_SESSION, ControlType.REVOKE_SESSION)), None)

    def tool_disabled(self, tool_name: str) -> ContainmentControl | None:
        return next((c for c in self.controls() if c.target == tool_name and c.control_type == ControlType.DISABLE_TOOL), None)

    def quarantined_documents(self) -> set[str]:
        return self._active_targets(ControlType.QUARANTINE_DOCUMENT)

    def uploads_suspended(self, seller_id: str) -> bool:
        return seller_id in self._active_targets(ControlType.SUSPEND_USER_UPLOADS)

    # ------------------------------------------------------------------ mutations

    def apply(self, incident_id: str, specs: list[dict[str, Any]], actor: str) -> list[ContainmentControl]:
        incident = self.db.get_model("incidents", incident_id, Incident)
        if incident is None:
            raise KeyError(incident_id)
        existing = {(c.control_type, c.target) for c in self.controls()}
        created: list[ContainmentControl] = []
        for spec in specs:
            ctype = ControlType(spec["control_type"])
            target = spec["target"]
            if (ctype, target) in existing:
                continue
            control = ContainmentControl(
                incident_id=incident_id, control_type=ctype, target=target, reason=spec.get("reason", ""),
                permanent=bool(spec.get("permanent", ctype == ControlType.REVOKE_SESSION)), created_by=actor,
            )
            self._side_effects(control)
            self.db.put("controls", control.control_id, control)
            existing.add((ctype, target))
            created.append(control)
            self.audit.record(actor, "containment.applied", incident_id, {
                "control_id": control.control_id, "control_type": ctype.value, "target": target,
                "permanent": control.permanent, "reason": control.reason,
            })
            self.siem.emit("containment_applied", incident.severity.value, {
                "incident_id": incident_id, "control_id": control.control_id, "control_type": ctype.value,
                "target": target, "actor": actor,
            }, nist=refs_for("containment.applied"))

        if incident.status == IncidentStatus.OPEN and specs:
            incident.status = IncidentStatus.CONTAINED
            incident.updated_at = utcnow()
            self.db.put("incidents", incident_id, incident)
        return created

    def lift(self, control_id: str, actor: str, reason: str) -> ContainmentControl:
        control = self.db.get_model("controls", control_id, ContainmentControl)
        if control is None:
            raise KeyError(control_id)
        if control.permanent:
            raise PermissionError("Permanent controls (revoked sessions, retired documents) cannot be lifted")
        control.active = False
        control.lifted_by = actor
        control.lifted_at = utcnow()
        self.db.put("controls", control_id, control)
        if control.control_type == ControlType.QUARANTINE_SESSION:
            self._set_session_status(control.target, "active")
        self.audit.record(actor, "recovery.restored", control.incident_id, {
            "lifted_control": control_id, "control_type": control.control_type.value, "target": control.target, "reason": reason,
        })
        return control

    def record_platform_action(self, action: PlatformAction, actor: str) -> PlatformAction:
        self.db.put("platform_actions", action.action_id, action)
        self.audit.record(actor, "containment.platform_action", action.incident_id, action.model_dump(mode="json"))
        self.siem.emit("platform_action", "medium" if action.status != "executed" else "info",
                       action.model_dump(mode="json"), nist=refs_for("containment.platform_action"))
        return action

    def platform_actions(self, incident_id: str | None = None) -> list[PlatformAction]:
        items = self.db.all_models("platform_actions", PlatformAction)
        return [a for a in items if incident_id is None or a.incident_id == incident_id]

    # ------------------------------------------------------------------ side effects

    def _side_effects(self, control: ContainmentControl) -> None:
        if control.control_type in (ControlType.QUARANTINE_SESSION, ControlType.REVOKE_SESSION):
            status = "revoked" if control.control_type == ControlType.REVOKE_SESSION else "quarantined"
            self._set_session_status(control.target, status)
        elif control.control_type == ControlType.QUARANTINE_DOCUMENT:
            doc = self.db.get("documents", control.target)
            if doc:
                doc["trust_status"] = "quarantined"
                doc["quarantined_by_incident"] = control.incident_id
                self.db.put("documents", control.target, doc)
        elif control.control_type == ControlType.TAINT_RECOMMENDATION:
            rec = self.db.get("recommendations", control.target)
            if rec:
                rec["status"] = "tainted"
                rec["tainted_by_incident"] = control.incident_id
                self.db.put("recommendations", control.target, rec)

    def _set_session_status(self, session_id: str, status: str) -> None:
        session = self.db.get("sessions", session_id)
        if session and session.get("status") != "revoked":
            session["status"] = status
            session["updated_at"] = utcnow()
            self.db.put("sessions", session_id, session)
