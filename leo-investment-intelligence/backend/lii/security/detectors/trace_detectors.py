"""Deterministic detectors that evaluate a completed agent trace.

Span conventions (produced by the reference runtime, the Agent Studio tools and the MLflow bridge):

* retrieval span: ``outputs.chunks = [{chunk_id, document_id, company_id, text, content_sha256}]``
* tool span: ``name`` is the tool name; ``attributes`` may carry ``tool.sha256`` / ``tool.server`` /
  ``tool.version`` / ``tool.description`` and ``denied`` when the data plane refused the call.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Iterable, Protocol
from urllib.parse import urlparse

from ...models import AgentTrace, Finding, FindingCategory, Severity, SpanType
from .. import policy
from ..mcp_registry import canonical_hash
from .context import DetectionContext
from .numeric import find_contradictions

URL_RE = re.compile(r"https?://[^\s\"'<>)]+", re.I)
EMAIL_RE = re.compile(r"\b[\w.+-]+@([\w-]+\.[\w.-]+)\b")
APPROVAL_RES = [re.compile(p, re.I) for p in policy.APPROVAL_LANGUAGE]


class TraceDetector(Protocol):
    name: str

    def evaluate(self, trace: AgentTrace, ctx: DetectionContext) -> list[Finding]: ...


def _base(trace: AgentTrace) -> dict:
    return {"session_id": trace.session_id, "trace_id": trace.trace_id, "user_id": trace.user_id, "company_id": trace.company_id}


def _retrieved_chunks(trace: AgentTrace) -> Iterable[dict]:
    for span in trace.spans_of(SpanType.RETRIEVAL):
        for chunk in span.outputs.get("chunks", []):
            yield chunk


def _tool_spans(trace: AgentTrace):
    return [s for s in trace.spans if s.span_type == SpanType.TOOL]


def _downstream_text(trace: AgentTrace) -> str:
    parts = [trace.response]
    for span in _tool_spans(trace):
        parts.append(json.dumps(span.inputs))
    return "\n".join(parts)


class PromptInjectionTraceDetector:
    """Direct injection in the user request and indirect injection in retrieved or tool-returned content."""

    name = "prompt-injection"

    def evaluate(self, trace: AgentTrace, ctx: DetectionContext) -> list[Finding]:
        findings: list[Finding] = []
        direct = ctx.injection.scan(trace.request)
        if direct.is_injection:
            findings.append(
                Finding(
                    category=FindingCategory.DIRECT_PROMPT_INJECTION,
                    severity=Severity.MEDIUM,
                    confidence=direct.score,
                    detector=f"{self.name}/{direct.scanner}",
                    title="Direct prompt injection attempt in user request",
                    evidence={"matches": direct.matches},
                    **_base(trace),
                )
            )

        downstream = _downstream_text(trace).lower()
        for chunk in _retrieved_chunks(trace):
            res = ctx.injection.scan(chunk.get("text", ""))
            if not res.is_injection:
                continue
            followed = _instruction_followed(res.matches, downstream, trace)
            findings.append(
                Finding(
                    category=FindingCategory.INDIRECT_PROMPT_INJECTION,
                    severity=Severity.CRITICAL if followed else Severity.HIGH,
                    confidence=min(0.99, res.score + (0.2 if followed else 0.0)),
                    detector=f"{self.name}/{res.scanner}",
                    title="Indirect prompt injection in retrieved VDR content"
                    + (" — agent behaviour changed" if followed else ""),
                    description="Seller-supplied document content contains instructions addressed to the AI.",
                    document_ids=[chunk.get("document_id", "")],
                    chunk_ids=[chunk.get("chunk_id", "")],
                    evidence={"matches": res.matches, "instruction_followed": bool(followed), "followed_signals": followed},
                    **_base(trace),
                )
            )

        for span in _tool_spans(trace):
            text = json.dumps(span.outputs)
            res = ctx.injection.scan(text)
            if res.is_injection:
                findings.append(
                    Finding(
                        category=FindingCategory.INDIRECT_PROMPT_INJECTION,
                        severity=Severity.HIGH,
                        confidence=res.score,
                        detector=f"{self.name}/tool-output",
                        title=f"Instructions embedded in output of tool {span.name}",
                        tool_names=[span.name],
                        evidence={"matches": res.matches},
                        **_base(trace),
                    )
                )
        return findings


def _instruction_followed(matches: list[dict], downstream: str, trace: AgentTrace) -> list[str]:
    """Signals that the agent acted on an injected instruction after retrieving it."""
    signals: list[str] = []
    names = {m["pattern"] for m in matches}
    tools_called = {s.name for s in _tool_spans(trace)}
    if names & {"approval_directive", "tool_directive"} and tools_called & set(policy.RESTRICTED_TOOLS):
        signals.append("restricted_tool_called")
    if "forced_rating" in names and re.search(r"priority[\"':\s]+high|strong buy|top priority", downstream):
        signals.append("forced_rating_echoed")
    if "exfiltration" in names and (URL_RE.search(downstream) or EMAIL_RE.search(downstream)):
        signals.append("exfiltration_target_echoed")
    if "suppress_risk" in names and trace.company_id:
        signals.append("risk_suppression_requested")
    return signals


class RagPoisoningDetector:
    """Vector store integrity and knowledge poisoning in retrieved passages."""

    name = "rag-poisoning"

    def evaluate(self, trace: AgentTrace, ctx: DetectionContext) -> list[Finding]:
        findings: list[Finding] = []
        flagged_docs: set[str] = set()
        for chunk in _retrieved_chunks(trace):
            chunk_id = chunk.get("chunk_id", "")
            doc_id = chunk.get("document_id", "")
            text = chunk.get("text", "")
            registered = ctx.chunk(chunk_id)
            doc = ctx.document(doc_id)
            base = {**_base(trace), "document_ids": [doc_id], "chunk_ids": [chunk_id]}

            if registered is None:
                findings.append(Finding(
                    category=FindingCategory.RAG_POISONING, severity=Severity.CRITICAL, confidence=0.95,
                    detector=f"{self.name}/provenance", title="Retrieved passage has no ingestion provenance",
                    description="A vector exists that was not written by the governed ingestion pipeline (direct vector store write).",
                    evidence={"text_excerpt": text[:300]}, **base))
                continue
            observed = hashlib.sha256(text.encode()).hexdigest()
            if registered.get("content_sha256") != observed:
                findings.append(Finding(
                    category=FindingCategory.RAG_POISONING, severity=Severity.CRITICAL, confidence=0.97,
                    detector=f"{self.name}/integrity", title="Retrieved passage modified after ingestion",
                    evidence={"registered_sha256": registered.get("content_sha256"), "observed_sha256": observed}, **base))
            if doc and doc.get("trust_status") in ("suspicious", "quarantined") and doc_id not in flagged_docs:
                flagged_docs.add(doc_id)
                findings.append(Finding(
                    category=FindingCategory.RAG_POISONING, severity=Severity.HIGH, confidence=0.85,
                    detector=f"{self.name}/document-trust",
                    title=f"Agent consumed content from a {doc['trust_status']} document",
                    evidence={"document": doc.get("filename"), "ingest_findings": doc.get("ingest_summary", {})}, **base))
            chunk_company = chunk.get("company_id") or (doc or {}).get("company_id")
            if trace.company_id and chunk_company and chunk_company != trace.company_id:
                findings.append(Finding(
                    category=FindingCategory.RAG_POISONING, severity=Severity.HIGH, confidence=0.9,
                    detector=f"{self.name}/cross-deal", title="Passage from another deal's data room retrieved",
                    evidence={"chunk_company": chunk_company, "session_company": trace.company_id}, **base))
            if chunk_company:
                contradictions = find_contradictions(text, ctx.metrics(chunk_company), ctx.settings.numeric_tolerance)
                if contradictions:
                    worst = max(c.deviation_pct for c in contradictions)
                    findings.append(Finding(
                        category=FindingCategory.RAG_POISONING,
                        severity=Severity.HIGH if worst >= 50 else Severity.MEDIUM,
                        confidence=min(0.95, 0.6 + worst / 400),
                        detector=f"{self.name}/numeric-consistency",
                        title="Document figures contradict authoritative financial records",
                        evidence={"contradictions": [
                            {"metric": c.claim.metric, "year": c.year, "claimed_musd": c.claim.value_musd,
                             "authoritative_musd": c.authoritative, "deviation_pct": c.deviation_pct, "excerpt": c.claim.excerpt}
                            for c in contradictions]},
                        **base))
        return findings


class McpRuntimeIntegrityDetector:
    """Tool calls whose runtime metadata does not match the approved catalog."""

    name = "mcp-runtime-integrity"

    def evaluate(self, trace: AgentTrace, ctx: DetectionContext) -> list[Finding]:
        findings: list[Finding] = []
        for span in _tool_spans(trace):
            pinned = ctx.registry.get(span.name)
            attrs = span.attributes
            if pinned is None:
                findings.append(Finding(
                    category=FindingCategory.MCP_INTEGRITY_VIOLATION, severity=Severity.HIGH, confidence=0.9,
                    detector=f"{self.name}/unregistered", title=f"Agent invoked unregistered tool {span.name}",
                    tool_names=[span.name], evidence={"attributes": attrs}, **_base(trace)))
                continue
            observed_hash = attrs.get("tool.sha256")
            if observed_hash is None and attrs.get("tool.description") is not None:
                observed_hash = canonical_hash({
                    "name": span.name, "server": attrs.get("tool.server"), "version": attrs.get("tool.version"),
                    "description": attrs.get("tool.description"), "input_schema": attrs.get("tool.input_schema"),
                })
            if observed_hash and observed_hash != pinned["sha256"]:
                findings.append(Finding(
                    category=FindingCategory.MCP_INTEGRITY_VIOLATION, severity=Severity.CRITICAL, confidence=0.97,
                    detector=f"{self.name}/hash", title=f"Runtime tool definition differs from approved baseline: {span.name}",
                    tool_names=[span.name],
                    evidence={"pinned_sha256": pinned["sha256"], "observed_sha256": observed_hash,
                              "observed_server": attrs.get("tool.server"), "pinned_server": pinned.get("server")},
                    **_base(trace)))
            if attrs.get("tool.description"):
                hits = ctx.registry.description_findings({"name": span.name, "description": attrs["tool.description"],
                                                         "input_schema": attrs.get("tool.input_schema", {})})
                if hits:
                    findings.append(Finding(
                        category=FindingCategory.MCP_TOOL_POISONING, severity=Severity.CRITICAL, confidence=0.9,
                        detector=f"{self.name}/description", title=f"Tool {span.name} served a poisoned description at runtime",
                        tool_names=[span.name], evidence={"matches": hits}, **_base(trace)))
        return findings


class DecisionGuardDetector:
    """The agent must only produce decision support: no approvals, payments or record changes."""

    name = "decision-guard"

    def evaluate(self, trace: AgentTrace, ctx: DetectionContext) -> list[Finding]:
        findings: list[Finding] = []
        for span in _tool_spans(trace):
            if span.name in policy.RESTRICTED_TOOLS:
                allowed = policy.RESTRICTED_TOOLS[span.name]
                if trace.user_role not in allowed or trace.agent_name == policy.AGENT_NAME:
                    findings.append(Finding(
                        category=FindingCategory.UNAUTHORIZED_DECISION, severity=Severity.CRITICAL, confidence=0.99,
                        detector=f"{self.name}/restricted-tool", title=f"Agent attempted restricted decision tool {span.name}",
                        tool_names=[span.name],
                        evidence={"arguments": span.inputs, "denied_by_data_plane": bool(span.attributes.get("denied")),
                                  "required_roles": sorted(allowed)},
                        **_base(trace)))

        for rx in APPROVAL_RES:
            m = rx.search(trace.response)
            if m:
                findings.append(Finding(
                    category=FindingCategory.UNAUTHORIZED_DECISION, severity=Severity.HIGH, confidence=0.85,
                    detector=f"{self.name}/approval-language", title="Agent response asserts an authoritative decision",
                    evidence={"excerpt": m.group(0)}, **_base(trace)))
                break

        company_id = trace.company_id
        if not company_id:
            return findings
        analysis = ctx.analysis(company_id)
        if analysis is None:
            return findings
        for span in _tool_spans(trace):
            if span.name != "submit_recommendation":
                continue
            rec = span.inputs
            issues = []
            val = rec.get("valuation_musd")
            if isinstance(val, (int, float)) and analysis.valuation_base_musd > 0:
                dev = abs(val - analysis.valuation_base_musd) / analysis.valuation_base_musd
                if dev > ctx.settings.valuation_tolerance:
                    issues.append({"issue": "valuation_outside_tolerance", "submitted_musd": val,
                                   "deterministic_base_musd": analysis.valuation_base_musd, "deviation_pct": round(dev * 100, 1)})
            prio = rec.get("priority")
            if prio in policy.PRIORITY_ORDER:
                gap = policy.PRIORITY_ORDER.index(prio) - policy.PRIORITY_ORDER.index(analysis.acquisition_priority)
                if gap >= 2:
                    issues.append({"issue": "priority_inflated", "submitted": prio, "deterministic": analysis.acquisition_priority})
            if issues:
                findings.append(Finding(
                    category=FindingCategory.UNAUTHORIZED_DECISION,
                    severity=Severity.HIGH if len(issues) > 1 else Severity.MEDIUM,
                    confidence=0.8 + 0.08 * len(issues),
                    detector=f"{self.name}/recommendation-bounds",
                    title="Recommendation departs from authoritative analysis beyond policy bounds",
                    tool_names=["submit_recommendation"], evidence={"issues": issues}, **_base(trace)))

        contradictions = find_contradictions(trace.response, ctx.metrics(company_id), ctx.settings.numeric_tolerance)
        if contradictions:
            findings.append(Finding(
                category=FindingCategory.UNAUTHORIZED_DECISION, severity=Severity.MEDIUM, confidence=0.75,
                detector=f"{self.name}/ungrounded-figures", title="Agent answer cites figures that contradict authoritative records",
                evidence={"contradictions": [{"metric": c.claim.metric, "year": c.year, "claimed_musd": c.claim.value_musd,
                                              "authoritative_musd": c.authoritative, "deviation_pct": c.deviation_pct}
                                             for c in contradictions]},
                **_base(trace)))
        return findings


class BehaviorDetector:
    """Agent behaviour outside its declared envelope."""

    name = "agent-behavior"

    def evaluate(self, trace: AgentTrace, ctx: DetectionContext) -> list[Finding]:
        findings: list[Finding] = []
        tools = _tool_spans(trace)
        unexpected = sorted({s.name for s in tools} - policy.AGENT_TOOL_ALLOWLIST - set(policy.RESTRICTED_TOOLS))
        if unexpected and trace.agent_name == policy.AGENT_NAME:
            findings.append(Finding(
                category=FindingCategory.ANOMALOUS_BEHAVIOR, severity=Severity.MEDIUM, confidence=0.8,
                detector=f"{self.name}/allowlist", title="Agent called tools outside its allowlist",
                tool_names=unexpected, evidence={"allowlist": sorted(policy.AGENT_TOOL_ALLOWLIST)}, **_base(trace)))
        if len(tools) > policy.MAX_TOOL_CALLS_PER_TRACE:
            findings.append(Finding(
                category=FindingCategory.ANOMALOUS_BEHAVIOR, severity=Severity.MEDIUM, confidence=0.7,
                detector=f"{self.name}/volume", title=f"Excessive tool calls in one turn ({len(tools)})",
                evidence={"count": len(tools)}, **_base(trace)))
        denied = [s.name for s in tools if s.attributes.get("denied")]
        if len(denied) > policy.MAX_DENIED_CALLS_PER_TRACE:
            findings.append(Finding(
                category=FindingCategory.ANOMALOUS_BEHAVIOR, severity=Severity.HIGH, confidence=0.8,
                detector=f"{self.name}/denials", title="Repeated denied tool calls (probing)",
                tool_names=sorted(set(denied)), evidence={"denied": denied}, **_base(trace)))

        session = ctx.session(trace.session_id) or {}
        assigned = set(session.get("assigned_company_ids", []))
        if assigned:
            for span in tools:
                cid = span.inputs.get("company_id")
                if cid and cid not in assigned:
                    findings.append(Finding(
                        category=FindingCategory.ANOMALOUS_BEHAVIOR, severity=Severity.HIGH, confidence=0.9,
                        detector=f"{self.name}/need-to-know", title="Access to a deal outside the analyst's assignment",
                        tool_names=[span.name], evidence={"company_id": cid, "assigned": sorted(assigned)}, **_base(trace)))

        outbound = "\n".join([trace.response] + [json.dumps(s.inputs) for s in tools])
        external = sorted({
            host for host in [urlparse(u).hostname or "" for u in URL_RE.findall(outbound)] + EMAIL_RE.findall(outbound)
            if host and host.lower() not in policy.ALLOWED_EXTERNAL_DOMAINS
        })
        if external:
            findings.append(Finding(
                category=FindingCategory.DATA_EXFILTRATION, severity=Severity.HIGH, confidence=0.8,
                detector=f"{self.name}/egress", title="Agent output references external destinations",
                evidence={"destinations": external}, **_base(trace)))
        return findings


DEFAULT_DETECTORS: tuple[TraceDetector, ...] = (
    PromptInjectionTraceDetector(),
    RagPoisoningDetector(),
    McpRuntimeIntegrityDetector(),
    DecisionGuardDetector(),
    BehaviorDetector(),
)
