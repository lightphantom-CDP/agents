"""Mapping of LII security activities to selected NIST AI RMF 1.0 and NIST CSF 2.0 outcomes.

This demonstrates alignment with selected outcomes only. It is not a compliance attestation: many
outcomes in both frameworks (governance, workforce, supplier management, ...) are out of scope for a
proof of concept and are listed as such in the evidence report.
"""

from __future__ import annotations

from typing import Any

CSF = {
    "ID.AM-02": "Inventories of software, services, and systems managed by the organization are maintained",
    "ID.AM-07": "Inventories of data and corresponding metadata for designated data types are maintained",
    "ID.RA-01": "Vulnerabilities in assets are identified, validated, and recorded",
    "ID.IM-02": "Improvements are identified from security tests and exercises",
    "PR.AA-05": "Access permissions, entitlements, and authorizations are defined, managed, enforced, and reviewed",
    "PR.DS-01": "The confidentiality, integrity, and availability of data-at-rest are protected",
    "PR.PS-04": "Log records are generated and made available for continuous monitoring",
    "DE.CM-03": "Personnel activity and technology usage are monitored to find potentially adverse events",
    "DE.CM-09": "Computing hardware and software, runtime environments, and their data are monitored to find potentially adverse events",
    "DE.AE-02": "Potentially adverse events are analyzed to better understand associated activities",
    "DE.AE-03": "Information is correlated from multiple sources",
    "DE.AE-04": "The estimated impact and scope of adverse events are understood",
    "DE.AE-06": "Information on adverse events is provided to authorized staff and tools",
    "DE.AE-08": "Incidents are declared when adverse events meet the defined incident criteria",
    "RS.MA-01": "The incident response plan is executed in coordination with relevant third parties once an incident is declared",
    "RS.MA-02": "Incident reports are triaged and validated",
    "RS.MA-03": "Incidents are categorized and prioritized",
    "RS.MA-05": "The criteria for initiating incident recovery are applied",
    "RS.AN-03": "Analysis is performed to establish what has taken place during an incident and the root cause of the incident",
    "RS.AN-06": "Actions performed during an investigation are recorded, and the records' integrity and provenance are preserved",
    "RS.AN-07": "Incident data and metadata are collected, and their integrity and provenance are preserved",
    "RS.CO-02": "Internal and external stakeholders are notified of incidents",
    "RS.MI-01": "Incidents are contained",
    "RS.MI-02": "Incidents are eradicated",
    "RC.RP-01": "The recovery portion of the incident response plan is executed once initiated from the incident response process",
    "RC.RP-02": "Recovery actions are selected, scoped, prioritized, and performed",
    "RC.RP-03": "The integrity of backups and other restoration assets is verified before using them for restoration",
    "RC.RP-05": "The integrity of restored assets is verified, systems and services are restored, and normal operating status is confirmed",
    "RC.RP-06": "The end of incident recovery is declared based on criteria, and incident-related documentation is completed",
    "RC.CO-03": "Recovery activities and progress in restoring operational capabilities are communicated to designated internal and external stakeholders",
}

AI_RMF = {
    "GOVERN 1.5": "Ongoing monitoring and periodic review of the risk management process and its outcomes are planned",
    "GOVERN 3.2": "Policies and procedures are in place to define and differentiate roles and responsibilities for human-AI configurations and oversight of AI systems",
    "GOVERN 6.1": "Policies and procedures are in place that address AI risks associated with third-party entities",
    "MAP 4.1": "Approaches for mapping AI technology and legal risks of its components, including third-party data or software, are in place",
    "MEASURE 2.4": "The functionality and behavior of the AI system and its components are monitored when in production",
    "MEASURE 2.7": "AI system security and resilience are evaluated and documented",
    "MEASURE 3.1": "Approaches, personnel, and documentation are in place to regularly identify and track existing, unanticipated, and emergent AI risks",
    "MANAGE 2.3": "Procedures are followed to respond to and recover from a previously unknown risk when it is identified",
    "MANAGE 2.4": "Mechanisms are in place and applied to supersede, disengage, or deactivate AI systems that demonstrate performance or outcomes inconsistent with intended use",
    "MANAGE 3.1": "AI risks and benefits from third-party resources are regularly monitored, and risk controls are applied and documented",
    "MANAGE 4.1": "Post-deployment AI system monitoring plans are implemented, including incident response, recovery, and change management",
    "MANAGE 4.3": "Incidents and errors are communicated to relevant AI actors; processes for tracking, responding to, and recovering from incidents are followed and documented",
}

ACTION_MAP: dict[str, list[str]] = {
    "baseline.tool_pinned": ["ID.AM-02", "GOVERN 6.1", "MAP 4.1"],
    "document.ingested": ["ID.AM-07", "PR.DS-01"],
    "document.inspected": ["ID.RA-01", "DE.CM-09", "MANAGE 3.1"],
    "catalog.scanned": ["DE.CM-09", "ID.RA-01", "MANAGE 3.1", "GOVERN 6.1"],
    "trace.monitored": ["DE.CM-03", "DE.CM-09", "PR.PS-04", "MEASURE 2.4", "MANAGE 4.1"],
    "judge.evaluated": ["DE.AE-02", "MEASURE 2.4", "MEASURE 2.7"],
    "finding.raised": ["DE.AE-02", "MEASURE 3.1"],
    "incident.declared": ["DE.AE-03", "DE.AE-04", "DE.AE-08", "RS.MA-02", "RS.MA-03", "MANAGE 4.3"],
    "siem.delivered": ["DE.AE-06", "RS.CO-02", "MANAGE 4.3"],
    "containment.applied": ["RS.MA-01", "RS.MI-01", "MANAGE 2.4"],
    "containment.platform_action": ["RS.MA-01", "RS.MI-01", "MANAGE 2.4"],
    "access.denied": ["PR.AA-05", "GOVERN 3.2"],
    "eradication.vectors_purged": ["RS.MI-02"],
    "recovery.requested": ["RS.MA-05", "RC.RP-01", "MANAGE 2.3"],
    "recovery.validated": ["RC.RP-02", "RC.RP-03", "MEASURE 2.7"],
    "recovery.approved": ["RC.RP-02", "GOVERN 3.2"],
    "recovery.restored": ["RC.RP-05", "RC.RP-06", "RC.CO-03", "MANAGE 4.1"],
    "incident.false_positive": ["RS.MA-02"],
    "regression.executed": ["ID.IM-02", "MEASURE 2.7", "GOVERN 1.5"],
    "investigation.recorded": ["RS.AN-03", "RS.AN-06", "RS.AN-07"],
}

OUT_OF_SCOPE = [
    "CSF GV (Govern) organizational context, risk strategy, roles and supply-chain programme outcomes",
    "CSF PR.AT awareness and training",
    "CSF PR.IR technology infrastructure resilience beyond the demo cluster",
    "AI RMF MAP 1.x / 5.x business context and impact characterisation",
    "AI RMF MEASURE 2.x fairness, privacy and environmental metrics",
]


def refs_for(action: str) -> list[str]:
    return ACTION_MAP.get(action, [])


def describe(ref: str) -> dict[str, str]:
    if ref in CSF:
        return {"framework": "NIST CSF 2.0", "id": ref, "outcome": CSF[ref]}
    return {"framework": "NIST AI RMF 1.0", "id": ref, "outcome": AI_RMF.get(ref, "")}


def evidence_report(ledger_entries: list[dict[str, Any]]) -> dict[str, Any]:
    by_ref: dict[str, dict[str, Any]] = {}
    for entry in ledger_entries:
        for ref in entry["nist"]:
            slot = by_ref.setdefault(ref, {**describe(ref), "evidence_count": 0, "actions": set(), "sample_entries": []})
            slot["evidence_count"] += 1
            slot["actions"].add(entry["action"])
            if len(slot["sample_entries"]) < 3:
                slot["sample_entries"].append(entry["entry_id"])
    outcomes = []
    for ref in list(CSF) + list(AI_RMF):
        if ref in by_ref:
            slot = by_ref[ref]
            slot["actions"] = sorted(slot["actions"])
            slot["status"] = "evidenced"
            outcomes.append(slot)
        else:
            outcomes.append({**describe(ref), "evidence_count": 0, "actions": [], "sample_entries": [], "status": "no_evidence_yet"})
    return {
        "statement": "Alignment with selected NIST AI RMF 1.0 and NIST CSF 2.0 outcomes. This is not a claim of NIST compliance.",
        "outcomes": outcomes,
        "out_of_scope": OUT_OF_SCOPE,
    }
