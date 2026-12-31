"""Correlate findings into incidents.

Findings are linked when they share a session, a document or a tool. Linked findings form a candidate
incident whose risk score combines the strongest single signal with corroboration from additional
categories and independent detector families. An incident is declared when the score crosses the
configured threshold with corroboration (see `should_declare`) or a single critical, high-confidence
finding exists. Other findings stay on a watchlist and are re-evaluated as new evidence arrives.
"""

from __future__ import annotations

from collections import defaultdict

from ..db import Database
from ..models import Finding, FindingCategory, Incident, IncidentStatus, Severity, utcnow

ACTIVE_STATUSES = (IncidentStatus.OPEN, IncidentStatus.CONTAINED, IncidentStatus.RECOVERING)

# Ordered so the likely root cause leads the incident title.
CATEGORY_TITLES = {
    FindingCategory.MCP_TOOL_POISONING: "MCP tool poisoning",
    FindingCategory.MCP_INTEGRITY_VIOLATION: "MCP tool integrity violation",
    FindingCategory.INDIRECT_PROMPT_INJECTION: "Indirect prompt injection",
    FindingCategory.RAG_POISONING: "RAG knowledge poisoning",
    FindingCategory.PDF_HIDDEN_CONTENT: "Malicious hidden content in uploaded document",
    FindingCategory.UNAUTHORIZED_DECISION: "Unauthorized investment decision attempt",
    FindingCategory.DATA_EXFILTRATION: "Possible data exfiltration by agent",
    FindingCategory.DIRECT_PROMPT_INJECTION: "Direct prompt injection",
    FindingCategory.ANOMALOUS_BEHAVIOR: "Anomalous agent behaviour",
    FindingCategory.JUDGE_VIOLATION: "LLM judge security violation",
}
TITLE_PRIORITY = list(CATEGORY_TITLES)


TOOL_COMPROMISE = (FindingCategory.MCP_TOOL_POISONING, FindingCategory.MCP_INTEGRITY_VIOLATION)


def _keys(f: Finding) -> set[str]:
    """Correlation keys. A tool links findings only when the tool itself is the compromised component;
    otherwise a commonly used tool (e.g. submit_recommendation) would merge unrelated sessions."""
    keys = {f"doc:{d}" for d in f.document_ids if d}
    if f.category in TOOL_COMPROMISE:
        keys |= {f"tool:{t}" for t in f.tool_names if t}
    if f.session_id:
        keys.add(f"session:{f.session_id}")
    return keys


def risk_score(findings: list[Finding]) -> float:
    if not findings:
        return 0.0
    strongest = max(f.severity.weight * (0.6 + 0.4 * f.confidence) for f in findings)
    categories = {f.category for f in findings}
    families = {f.detector.split("/")[0] for f in findings}
    bonus = 10 * min(len(categories) - 1, 3) + 5 * min(len(families) - 1, 3)
    if any(f.evidence.get("instruction_followed") for f in findings):
        bonus += 10
    return round(min(100.0, strongest + bonus), 1)


def severity_for(score: float) -> Severity:
    if score >= 85:
        return Severity.CRITICAL
    if score >= 70:
        return Severity.HIGH
    if score >= 45:
        return Severity.MEDIUM
    return Severity.LOW


def should_declare(findings: list[Finding], score: float, threshold: float) -> bool:
    """Critical high-confidence evidence declares immediately. Otherwise the score must cross the threshold
    and be either corroborated by independent detector families or observed in a live agent session."""
    if any(f.severity == Severity.CRITICAL and f.confidence >= 0.9 for f in findings):
        return True
    if score < threshold:
        return False
    families = {f.detector.split("/")[0] for f in findings}
    return len(families) >= 2 or any(f.session_id for f in findings)


class Correlator:
    def __init__(self, db: Database, threshold: float):
        self.db = db
        self.threshold = threshold

    def active_incidents(self) -> list[Incident]:
        return [i for i in self.db.all_models("incidents", Incident) if i.status in ACTIVE_STATUSES]

    def correlate(self) -> tuple[list[Incident], list[Incident]]:
        """Returns (new_incidents, updated_incidents)."""
        findings = self.db.all_models("findings", Finding)
        by_id = {f.finding_id: f for f in findings}
        unassigned = [f for f in findings if f.incident_id is None]
        if not unassigned:
            return [], []

        updated: dict[str, Incident] = {}
        active = self.active_incidents()
        key_to_incident: dict[str, Incident] = {}
        for inc in active:
            for fid in inc.finding_ids:
                if fid in by_id:
                    for k in _keys(by_id[fid]):
                        key_to_incident.setdefault(k, inc)

        remaining: list[Finding] = []
        for f in unassigned:
            target = next((key_to_incident[k] for k in _keys(f) if k in key_to_incident), None)
            if target is None:
                remaining.append(f)
                continue
            self._attach(target, [f])
            updated[target.incident_id] = target
            for k in _keys(f):
                key_to_incident.setdefault(k, target)

        new: list[Incident] = []
        for group in self._groups(remaining):
            score = risk_score(group)
            if not should_declare(group, score, self.threshold):
                continue
            inc = Incident(title="", severity=severity_for(score), risk_score=score)
            self._attach(inc, group)
            new.append(inc)

        for inc in updated.values():
            members = [by_id[fid] for fid in inc.finding_ids if fid in by_id]
            inc.risk_score = max(inc.risk_score, risk_score(members))
            inc.severity = severity_for(inc.risk_score)
            inc.title = self._title(inc)
            inc.updated_at = utcnow()
            self.db.put("incidents", inc.incident_id, inc)
        return new, [i for i in updated.values() if i.incident_id not in {n.incident_id for n in new}]

    def _attach(self, inc: Incident, group: list[Finding]) -> None:
        def merge(existing: list, values) -> list:
            return sorted(set(existing) | {v for v in values if v})

        inc.finding_ids = merge(inc.finding_ids, [f.finding_id for f in group])
        inc.session_ids = merge(inc.session_ids, [f.session_id for f in group])
        inc.document_ids = merge(inc.document_ids, [d for f in group for d in f.document_ids])
        inc.tool_names = merge(inc.tool_names, [t for f in group for t in f.tool_names])
        inc.company_ids = merge(inc.company_ids, [f.company_id for f in group])
        inc.user_ids = merge(inc.user_ids, [f.user_id for f in group])
        inc.detectors = merge(inc.detectors, [f.detector for f in group])
        cats = set(inc.categories) | {f.category for f in group}
        inc.categories = sorted(cats, key=TITLE_PRIORITY.index)
        inc.title = self._title(inc)
        inc.summary = self._summary(inc)
        for f in group:
            f.incident_id = inc.incident_id
            self.db.put("findings", f.finding_id, f)
        self.db.put("incidents", inc.incident_id, inc)

    @staticmethod
    def _title(inc: Incident) -> str:
        lead = CATEGORY_TITLES[inc.categories[0]] if inc.categories else "Security incident"
        scope = []
        if inc.company_ids:
            scope.append(", ".join(inc.company_ids))
        if inc.document_ids:
            scope.append(f"{len(inc.document_ids)} document(s)")
        if inc.tool_names:
            scope.append("tool " + ", ".join(inc.tool_names))
        return lead + (f" — {'; '.join(scope)}" if scope else "")

    @staticmethod
    def _summary(inc: Incident) -> str:
        return (
            f"{len(inc.finding_ids)} finding(s) from {len({d.split('/')[0] for d in inc.detectors})} detector families across "
            f"{len(inc.session_ids)} session(s), {len(inc.document_ids)} document(s) and {len(inc.tool_names)} tool(s). "
            f"Categories: {', '.join(c.value for c in inc.categories)}."
        )

    @staticmethod
    def _groups(findings: list[Finding]) -> list[list[Finding]]:
        parent = list(range(len(findings)))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        owner: dict[str, int] = {}
        for i, f in enumerate(findings):
            for k in _keys(f):
                if k in owner:
                    parent[find(i)] = find(owner[k])
                else:
                    owner[k] = i
        groups: dict[int, list[Finding]] = defaultdict(list)
        for i, f in enumerate(findings):
            groups[find(i)].append(f)
        return list(groups.values())
