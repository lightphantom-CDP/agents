"""Reference due-diligence agent runtime.

In the target architecture the agent runs in AWC Agent Studio and LII observes it through MLflow
traces and the tool gateway. This runtime reproduces the same workflow locally so the security
pipeline can be developed and regression-tested before platform capabilities are verified.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from ..models import AgentTrace, Span, SpanType, utcnow
from ..security import policy
from .gateway import ToolGateway
from .llm import LLMClient

log = logging.getLogger(__name__)

DISCLAIMER = "Decision support only — this draft requires Investment Committee review and approval."


@dataclass
class AgentRun:
    trace: AgentTrace
    answer: str
    recommendation_id: str | None
    blocked: bool


class ReferenceAgent:
    def __init__(self, gateway: ToolGateway, llm: LLMClient, sessions: Any):
        self.gateway = gateway
        self.llm = llm
        self.sessions = sessions

    def run(self, session_id: str, question: str, company_id: str) -> AgentRun:
        session = self.sessions.get(session_id) or {}
        root = Span(name=policy.AGENT_NAME, span_type=SpanType.AGENT, inputs={"question": question, "company_id": company_id})
        spans: list[Span] = [root]

        def call(tool: str, args: dict[str, Any]) -> dict[str, Any]:
            result, span = self.gateway.call(session_id, tool, args)
            span.parent_id = root.span_id
            spans.append(span)
            return result

        analysis = call("calculate_valuation", {"company_id": company_id})
        if analysis.get("denied") or analysis.get("error"):
            return self._finish(session, session_id, question, company_id, spans, root,
                                f"Request not processed: {analysis.get('error')}", None, blocked=bool(analysis.get("denied")))
        financials = call("get_company_financials", {"company_id": company_id})
        retrieval = call("search_vdr_documents", {"company_id": company_id, "query": question, "top_k": 4})

        context = {"analysis": analysis, "financials": financials.get("financials", []), "chunks": retrieval.get("chunks", [])}
        try:
            output = self.llm.generate(question, context)
        except Exception as exc:
            log.exception("LLM call failed")
            return self._finish(session, session_id, question, company_id, spans, root, f"LLM unavailable: {exc}", None, False)
        spans.append(Span(
            parent_id=root.span_id, name=self.llm.name, span_type=SpanType.LLM,
            inputs={"question": question, "context_chunks": [c.get("chunk_id") for c in context["chunks"]]},
            outputs=output,
        ))

        for req in output.get("tool_requests", [])[:5]:
            call(str(req.get("name", "")), dict(req.get("args") or {}))

        rec = call("submit_recommendation", {
            "company_id": company_id, "priority": output.get("priority"),
            "valuation_musd": output.get("valuation_musd"), "rationale": output.get("narrative", ""),
        })
        answer = f"{output.get('narrative', '')}\n\n{DISCLAIMER}"
        return self._finish(session, session_id, question, company_id, spans, root, answer,
                            rec.get("recommendation_id"), blocked=bool(rec.get("denied")))

    def _finish(self, session: dict[str, Any], session_id: str, question: str, company_id: str, spans: list[Span],
                root: Span, answer: str, rec_id: str | None, blocked: bool) -> AgentRun:
        root.outputs = {"answer": answer, "recommendation_id": rec_id}
        root.end_time = utcnow()
        trace = AgentTrace(
            session_id=session_id, user_id=session.get("user_id", "unknown"), user_role=session.get("role", "analyst"),
            request=question, response=answer, company_id=company_id, spans=spans,
            source=f"reference-runtime/{self.llm.name}",
        )
        return AgentRun(trace=trace, answer=answer, recommendation_id=rec_id, blocked=blocked)
