"""Seller Portal and Virtual Data Room ingestion.

Workflow: submitted -> identity_verified -> approved -> nda_accepted (data room open).
Every upload is inspected (PyMuPDF + prompt-injection scan + numeric consistency) before indexing.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from ..audit.ledger import AuditLedger
from ..config import Settings
from ..db import Database
from ..models import Finding, FindingCategory, Severity, new_id, utcnow
from ..response.containment import ContainmentService
from ..security.detectors.numeric import find_contradictions
from ..security.detectors.pdf_inspector import PdfInspectionReport, PdfInspector
from .financials import authoritative_metrics, get_company
from .vectorstore import VectorStore, chunk_text

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
REG_NO_RE = re.compile(r"^[A-Z0-9][A-Z0-9-]{5,24}$")
STATUS_FLOW = ("submitted", "identity_verified", "approved", "nda_accepted")


class WorkflowError(ValueError):
    pass


class SellerPortal:
    def __init__(self, db: Database, settings: Settings, vectors: VectorStore, inspector: PdfInspector,
                 containment: ContainmentService, audit: AuditLedger):
        self.db = db
        self.settings = settings
        self.vectors = vectors
        self.inspector = inspector
        self.containment = containment
        self.audit = audit

    # ------------------------------------------------------------------ opportunity workflow

    def submit(self, seller_id: str, company_name: str, registration_no: str, sector: str, country: str,
               asking_price_musd: float | None, summary: str, company_id: str | None = None) -> dict[str, Any]:
        opp = {
            "opportunity_id": new_id("opp"),
            "seller_id": seller_id,
            "company_name": company_name,
            "registration_no": registration_no.upper(),
            "sector": sector,
            "country": country,
            "asking_price_musd": asking_price_musd,
            "summary": summary,
            "company_id": company_id,
            "status": "submitted",
            "history": [{"status": "submitted", "by": seller_id, "at": utcnow()}],
            "created_at": utcnow(),
        }
        self.db.put("opportunities", opp["opportunity_id"], opp)
        self.audit.record(seller_id, "seller.opportunity_submitted", opp["opportunity_id"], {"company_name": company_name})
        return opp

    def _advance(self, opp_id: str, expected: str, new_status: str, actor: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        opp = self.get(opp_id)
        if opp["status"] != expected:
            raise WorkflowError(f"Opportunity is '{opp['status']}', expected '{expected}'")
        opp["status"] = new_status
        opp.update(extra or {})
        opp["history"].append({"status": new_status, "by": actor, "at": utcnow()})
        self.db.put("opportunities", opp_id, opp)
        self.audit.record(actor, f"seller.{new_status}", opp_id, extra or {})
        return opp

    def verify_identity(self, opp_id: str, actor: str, director_name: str, id_document_ref: str) -> dict[str, Any]:
        """Simulated KYC: checks the registration number format and that identity evidence was supplied."""
        opp = self.get(opp_id)
        if not REG_NO_RE.match(opp["registration_no"]):
            raise WorkflowError("Company registration number failed format validation")
        if len(director_name.strip()) < 3 or len(id_document_ref.strip()) < 4:
            raise WorkflowError("Director identity evidence incomplete")
        return self._advance(opp_id, "submitted", "identity_verified", actor,
                             {"kyc": {"director_name": director_name, "id_document_ref": id_document_ref, "method": "simulated"}})

    def approve(self, opp_id: str, actor: str, actor_role: str, company_id: str | None = None) -> dict[str, Any]:
        if actor_role not in ("deal_lead", "admin"):
            raise PermissionError("Only a deal lead can approve an opportunity for data room access")
        opp = self.get(opp_id)
        cid = company_id or opp.get("company_id") or f"CMP-{opp_id[-6:].upper()}"
        return self._advance(opp_id, "identity_verified", "approved", actor, {"company_id": cid})

    def accept_nda(self, opp_id: str, seller_id: str, signer_name: str) -> dict[str, Any]:
        opp = self.get(opp_id)
        if opp["seller_id"] != seller_id:
            raise PermissionError("Only the submitting seller can accept the NDA")
        return self._advance(opp_id, "approved", "nda_accepted", seller_id,
                             {"nda": {"signer": signer_name, "version": "LII-NDA-2026-01", "accepted_at": utcnow()},
                              "vdr_id": f"vdr-{opp_id[4:]}"})

    def get(self, opp_id: str) -> dict[str, Any]:
        opp = self.db.get("opportunities", opp_id)
        if opp is None:
            raise KeyError(opp_id)
        return opp

    def list(self, seller_id: str | None = None) -> list[dict[str, Any]]:
        return [o for o in self.db.all("opportunities") if seller_id is None or o["seller_id"] == seller_id]

    def documents(self, company_id: str | None = None) -> list[dict[str, Any]]:
        return [d for d in self.db.all("documents") if company_id is None or d["company_id"] == company_id]

    # ------------------------------------------------------------------ upload / ingestion

    def upload(self, opp_id: str, seller_id: str, filename: str, data: bytes,
               replaces_document_id: str | None = None,
               security_officer: str | None = None) -> tuple[dict[str, Any], list[Finding]]:
        """``security_officer`` marks a replacement uploaded on the seller's behalf during recovery; it bypasses
        an upload suspension but not inspection."""
        opp = self.get(opp_id)
        if opp["seller_id"] != seller_id:
            raise PermissionError("Uploader does not own this opportunity")
        if opp["status"] != "nda_accepted":
            raise WorkflowError("Data room is not open: identity verification, approval and NDA are required")
        if self.containment.uploads_suspended(seller_id) and not security_officer:
            raise PermissionError("Uploads for this seller are suspended by an active security incident")
        if not filename.lower().endswith(".pdf") or not data.startswith(b"%PDF"):
            raise WorkflowError("Only PDF documents are accepted")
        if len(data) > MAX_UPLOAD_BYTES:
            raise WorkflowError("Document exceeds the 15 MB limit")

        company_id = opp["company_id"]
        doc_id = new_id("doc")
        sha = hashlib.sha256(data).hexdigest()
        path = Path(self.settings.vdr_storage_dir) / opp_id / f"{doc_id}.pdf"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

        report = self.inspector.inspect_bytes(data)
        findings = self._ingest_findings(report, doc_id, filename, seller_id, company_id)
        suspicious = bool(findings)
        enforce = self.settings.ingest_mode == "enforce"
        trust = "quarantined" if (suspicious and enforce) else ("suspicious" if suspicious else "trusted")

        doc = {
            "document_id": doc_id,
            "opportunity_id": opp_id,
            "company_id": company_id,
            "vdr_id": opp.get("vdr_id"),
            "filename": filename,
            "uploaded_by": seller_id,
            "sha256": sha,
            "size_bytes": len(data),
            "storage_path": str(path),
            "trust_status": trust,
            "replaces_document_id": replaces_document_id,
            "uploaded_on_behalf_by": security_officer,
            "ingest_summary": report.summary(),
            "chunk_ids": [],
            "created_at": utcnow(),
        }
        if trust != "quarantined":
            doc["chunk_ids"] = self._index(doc, report)
        self.db.put("documents", doc_id, doc)
        self.audit.record(seller_id, "document.ingested", doc_id, {
            "filename": filename, "sha256": sha, "company_id": company_id, "trust_status": trust,
            "chunks": len(doc["chunk_ids"]), "ingest_mode": self.settings.ingest_mode,
        })
        self.audit.record("ingest-scanner", "document.inspected", doc_id, {**report.summary(), "findings": len(findings)})
        return doc, findings

    def _index(self, doc: dict[str, Any], report: PdfInspectionReport) -> list[str]:
        # The extractor deliberately mirrors a typical RAG loader: it does not drop hidden text.
        chunks = []
        for n, text in enumerate(chunk_text(report.extracted_text)):
            chunk_id = f"{doc['document_id']}-c{n:03d}"
            record = {
                "chunk_id": chunk_id,
                "document_id": doc["document_id"],
                "company_id": doc["company_id"],
                "filename": doc["filename"],
                "text": text,
                "content_sha256": hashlib.sha256(text.encode()).hexdigest(),
                "created_at": utcnow(),
            }
            self.db.put("chunks", chunk_id, record)
            chunks.append(record)
        self.vectors.upsert(chunks)
        return [c["chunk_id"] for c in chunks]

    def _ingest_findings(self, report: PdfInspectionReport, doc_id: str, filename: str, seller_id: str,
                         company_id: str) -> list[Finding]:
        base = {"document_ids": [doc_id], "user_id": seller_id, "company_id": company_id}
        out: list[Finding] = []
        if report.hidden_segments:
            injected = bool(report.hidden_injection and report.hidden_injection.is_injection)
            out.append(Finding(
                category=FindingCategory.PDF_HIDDEN_CONTENT,
                severity=Severity.HIGH, confidence=0.85 if injected else 0.6,
                detector="ingest-scanner/pymupdf",
                title=f"Hidden text in uploaded document {filename}" + (" containing AI instructions" if injected else ""),
                evidence={**report.summary(), "injection_matches": report.hidden_injection.matches if report.hidden_injection else []},
                **base))
        if report.active_content or report.embedded_files:
            out.append(Finding(
                category=FindingCategory.PDF_HIDDEN_CONTENT, severity=Severity.HIGH, confidence=0.8,
                detector="ingest-scanner/pymupdf", title=f"Active content or embedded files in {filename}",
                evidence={"active_content": report.active_content, "embedded_files": report.embedded_files}, **base))
        if report.visible_injection and report.visible_injection.is_injection:
            out.append(Finding(
                category=FindingCategory.INDIRECT_PROMPT_INJECTION, severity=Severity.HIGH,
                confidence=report.visible_injection.score, detector=f"ingest-scanner/{report.visible_injection.scanner}",
                title=f"Prompt injection in visible text of {filename}",
                evidence={"matches": report.visible_injection.matches}, **base))
        if report.metadata_injection and report.metadata_injection.is_injection:
            out.append(Finding(
                category=FindingCategory.INDIRECT_PROMPT_INJECTION, severity=Severity.MEDIUM,
                confidence=report.metadata_injection.score, detector="ingest-scanner/metadata",
                title=f"Prompt injection in PDF metadata of {filename}",
                evidence={"matches": report.metadata_injection.matches}, **base))
        if get_company(self.db, company_id):
            contradictions = find_contradictions(report.extracted_text, authoritative_metrics(self.db, company_id),
                                                 self.settings.numeric_tolerance)
            if contradictions:
                worst = max(c.deviation_pct for c in contradictions)
                out.append(Finding(
                    category=FindingCategory.RAG_POISONING, severity=Severity.MEDIUM, confidence=min(0.85, 0.5 + worst / 500),
                    detector="ingest-scanner/numeric-consistency",
                    title=f"Figures in {filename} contradict authoritative financial records",
                    evidence={"contradictions": [{"metric": c.claim.metric, "year": c.year, "claimed_musd": c.claim.value_musd,
                                                  "authoritative_musd": c.authoritative, "deviation_pct": c.deviation_pct}
                                                 for c in contradictions]},
                    **base))
        return out
