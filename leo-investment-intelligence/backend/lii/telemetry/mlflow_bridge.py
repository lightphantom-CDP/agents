"""Bridge between LII and the MLflow instance embedded in AWC Agent Studio.

Every MLflow API used here is feature-detected at start-up and reported by ``capabilities()``; nothing
is assumed about the AWC build (documented as MLflow 3.17.2) until the capability matrix in
``docs/CAPABILITY-VERIFICATION.md`` has been confirmed. Missing capabilities degrade to no-ops and the
data-plane telemetry from the tool gateway remains the source of truth.

Responsibilities:
* pull Agent Studio traces (``mlflow.search_traces``) and normalise them to ``AgentTrace``;
* write detector results back as assessments (``mlflow.log_feedback``) so they are visible next to the
  trace in the MLflow UI and to native LLM judges;
* optionally mirror reference-runtime traces into MLflow (``mlflow.start_span``).
"""

from __future__ import annotations

import logging
from typing import Any

from ..models import AgentTrace, Finding, Span, SpanType

log = logging.getLogger(__name__)

SPAN_TYPE_MAP = {
    "LLM": SpanType.LLM, "CHAT_MODEL": SpanType.LLM, "TOOL": SpanType.TOOL, "RETRIEVER": SpanType.RETRIEVAL,
    "AGENT": SpanType.AGENT, "CHAIN": SpanType.AGENT, "GUARDRAIL": SpanType.GUARDRAIL,
}
SESSION_KEYS = ("mlflow.trace.session", "session_id", "lii.session_id")
USER_KEYS = ("mlflow.trace.user", "user_id", "lii.user_id")


class MlflowBridge:
    def __init__(self, tracking_uri: str, experiment: str):
        import mlflow  # noqa: F401 - optional dependency

        self.mlflow = mlflow
        mlflow.set_tracking_uri(tracking_uri)
        exp = mlflow.set_experiment(experiment)
        self.experiment_id = exp.experiment_id
        self._caps = {
            "search_traces": hasattr(mlflow, "search_traces"),
            "log_feedback": hasattr(mlflow, "log_feedback"),
            "start_span": hasattr(mlflow, "start_span"),
            "update_current_trace": hasattr(mlflow, "update_current_trace"),
            "genai_make_judge": self._has("mlflow.genai.judges", "make_judge"),
            "version": getattr(mlflow, "__version__", "unknown"),
        }

    @staticmethod
    def _has(module: str, attr: str) -> bool:
        try:
            mod = __import__(module, fromlist=[attr])
            return hasattr(mod, attr)
        except Exception:
            return False

    @classmethod
    def try_create(cls, tracking_uri: str, experiment: str) -> "MlflowBridge | None":
        if not tracking_uri:
            return None
        try:
            return cls(tracking_uri, experiment)
        except Exception as exc:
            log.warning("MLflow bridge disabled: %s", exc)
            return None

    def capabilities(self) -> dict[str, Any]:
        return dict(self._caps)

    # ------------------------------------------------------------------ pull

    def fetch_traces(self, since_ms: int, max_results: int = 200) -> list[AgentTrace]:
        if not self._caps["search_traces"]:
            return []
        traces = self.mlflow.search_traces(
            experiment_ids=[self.experiment_id], filter_string=f"timestamp_ms > {since_ms}",
            max_results=max_results, return_type="list",
        )
        return [self.to_agent_trace(t) for t in traces]

    def to_agent_trace(self, t: Any) -> AgentTrace:
        info = t.info
        trace_id = getattr(info, "trace_id", None) or getattr(info, "request_id")
        meta = {**(getattr(info, "trace_metadata", None) or getattr(info, "request_metadata", None) or {}),
                **(getattr(info, "tags", None) or {})}
        spans: list[Span] = []
        for s in t.data.spans:
            stype = SPAN_TYPE_MAP.get(str(getattr(s, "span_type", "")).upper(), SpanType.AGENT)
            outputs = s.outputs if isinstance(s.outputs, dict) else {"value": s.outputs}
            if stype == SpanType.RETRIEVAL:
                outputs = {"chunks": [self._doc_to_chunk(d) for d in (s.outputs or [])]}
            spans.append(Span(
                span_id=s.span_id, parent_id=s.parent_id, name=s.name, span_type=stype,
                inputs=s.inputs if isinstance(s.inputs, dict) else {"value": s.inputs},
                outputs=outputs, attributes=dict(s.attributes or {}),
                status=str(getattr(getattr(s, "status", None), "status_code", "ok")).lower(),
            ))
        root = next((s for s in spans if s.parent_id is None), None)
        return AgentTrace(
            trace_id=trace_id,
            session_id=next((meta[k] for k in SESSION_KEYS if meta.get(k)), f"mlflow-{trace_id}"),
            user_id=next((meta[k] for k in USER_KEYS if meta.get(k)), "unknown"),
            request=str((root.inputs if root else {}).get("value", root.inputs if root else "")),
            response=str((root.outputs if root else {}).get("value", root.outputs if root else "")),
            company_id=meta.get("lii.company_id"),
            source="mlflow",
            spans=spans,
        )

    @staticmethod
    def _doc_to_chunk(d: Any) -> dict[str, Any]:
        if isinstance(d, dict):
            meta = d.get("metadata", {}) or {}
            text = d.get("page_content") or d.get("text", "")
        else:
            meta = getattr(d, "metadata", {}) or {}
            text = getattr(d, "page_content", "")
        return {"chunk_id": meta.get("chunk_id", ""), "document_id": meta.get("document_id", meta.get("doc_uri", "")),
                "company_id": meta.get("company_id"), "text": text}

    # ------------------------------------------------------------------ push

    def log_assessments(self, trace: AgentTrace, findings: list[Finding]) -> None:
        if not self._caps["log_feedback"] or not trace.source.startswith("mlflow"):
            return
        try:
            from mlflow.entities import AssessmentSource

            for f in findings:
                self.mlflow.log_feedback(
                    trace_id=trace.trace_id, name=f"lii.{f.category.value}", value=False,
                    rationale=f"[{f.severity.value}] {f.title}",
                    source=AssessmentSource(source_type="CODE", source_id=f.detector),
                    metadata={"finding_id": f.finding_id, "incident_id": f.incident_id or ""},
                )
            if not findings:
                self.mlflow.log_feedback(trace_id=trace.trace_id, name="lii.security_monitor", value=True,
                                         source=AssessmentSource(source_type="CODE", source_id="lii-monitor"))
        except Exception as exc:
            log.warning("MLflow assessment logging failed: %s", exc)

    def mirror_trace(self, trace: AgentTrace) -> str | None:
        """Write a reference-runtime trace into MLflow. Returns the MLflow trace id."""
        if not self._caps["start_span"]:
            return None
        mlflow = self.mlflow
        try:
            root = trace.spans[0] if trace.spans else None
            with mlflow.start_span(name=root.name if root else trace.agent_name, span_type="AGENT") as rs:
                rs.set_inputs({"request": trace.request, "company_id": trace.company_id})
                if self._caps["update_current_trace"]:
                    mlflow.update_current_trace(metadata={"mlflow.trace.session": trace.session_id,
                                                          "mlflow.trace.user": trace.user_id,
                                                          "lii.company_id": trace.company_id or "",
                                                          "lii.trace_id": trace.trace_id})
                for s in trace.spans[1:]:
                    kind = {SpanType.LLM: "LLM", SpanType.TOOL: "TOOL", SpanType.RETRIEVAL: "RETRIEVER"}.get(s.span_type, "UNKNOWN")
                    with mlflow.start_span(name=s.name, span_type=kind) as cs:
                        cs.set_inputs(s.inputs)
                        cs.set_outputs(s.outputs)
                        cs.set_attributes({k: str(v) for k, v in s.attributes.items()})
                rs.set_outputs({"response": trace.response})
            return getattr(rs, "trace_id", None) or getattr(rs, "request_id", None)
        except Exception as exc:
            log.warning("MLflow trace mirroring failed: %s", exc)
            return None
