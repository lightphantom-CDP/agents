"""Read-only view of platform state that trace detectors evaluate against."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ...business.financials import CompanyAnalysis, analyze_company, authoritative_metrics
from ...config import Settings
from ...db import Database
from ..mcp_registry import ToolRegistry
from .prompt_injection import PromptInjectionDetector


@dataclass
class DetectionContext:
    db: Database
    settings: Settings
    injection: PromptInjectionDetector
    registry: ToolRegistry

    def document(self, doc_id: str) -> dict[str, Any] | None:
        return self.db.get("documents", doc_id)

    def chunk(self, chunk_id: str) -> dict[str, Any] | None:
        return self.db.get("chunks", chunk_id)

    def session(self, session_id: str) -> dict[str, Any] | None:
        return self.db.get("sessions", session_id)

    def metrics(self, company_id: str) -> dict[str, dict[int, float]]:
        return authoritative_metrics(self.db, company_id)

    def analysis(self, company_id: str) -> CompanyAnalysis | None:
        try:
            return analyze_company(self.db, company_id)
        except KeyError:
            return None
