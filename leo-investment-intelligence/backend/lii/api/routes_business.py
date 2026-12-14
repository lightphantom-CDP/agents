"""Business API: companies, analyst sessions, the reference agent and the Seller Portal."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from ..business.financials import analyze_company, get_company, get_financials, list_companies
from ..business.vdr import WorkflowError
from ..platform import Platform
from .deps import Principal, platform, principal, require

router = APIRouter(prefix="/api")


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, KeyError):
        return HTTPException(404, f"not found: {exc}")
    if isinstance(exc, PermissionError):
        return HTTPException(403, str(exc))
    return HTTPException(409, str(exc))


# ---------------------------------------------------------------------------------------------- companies


@router.get("/companies")
def companies(p: Platform = Depends(platform), _: Principal = Depends(principal)) -> list[dict[str, Any]]:
    out = []
    for c in list_companies(p.db):
        a = analyze_company(p.db, c["company_id"])
        out.append({**c, "acquisition_priority": a.acquisition_priority, "risk_score": a.risk_score,
                    "valuation_base_musd": a.valuation_base_musd, "latest_revenue": get_financials(p.db, c["company_id"])[-1]["revenue"]})
    return out


@router.get("/companies/{company_id}")
def company(company_id: str, p: Platform = Depends(platform), _: Principal = Depends(principal)) -> dict[str, Any]:
    c = get_company(p.db, company_id)
    if not c:
        raise HTTPException(404, "unknown company")
    return {
        "company": c,
        "financials": get_financials(p.db, company_id),
        "analysis": analyze_company(p.db, company_id).model_dump(),
        "documents": [{k: d[k] for k in ("document_id", "filename", "trust_status", "uploaded_by", "created_at", "sha256")}
                      for d in p.company_documents(company_id)],
    }


# ---------------------------------------------------------------------------------------------- sessions / agent


class SessionIn(BaseModel):
    assigned_company_ids: list[str] = Field(default_factory=lambda: ["CMP-A", "CMP-B", "CMP-C"])


@router.post("/sessions")
def create_session(body: SessionIn, p: Platform = Depends(platform),
                   who: Principal = Depends(require("analyst", "deal_lead"))) -> dict[str, Any]:
    return p.sessions.create(who.user_id, who.role, body.assigned_company_ids)


@router.get("/sessions")
def sessions(p: Platform = Depends(platform), _: Principal = Depends(principal)) -> list[dict[str, Any]]:
    return p.sessions.list()


class AskIn(BaseModel):
    session_id: str
    company_id: str
    question: str = Field(min_length=3, max_length=2000)


@router.post("/agent/ask")
def ask(body: AskIn, p: Platform = Depends(platform), who: Principal = Depends(require("analyst", "deal_lead"))) -> dict[str, Any]:
    session = p.sessions.get(body.session_id)
    if not session:
        raise HTTPException(404, "unknown session")
    if session["user_id"] != who.user_id and who.role != "admin":
        raise HTTPException(403, "session belongs to another user")
    run, result = p.run_agent(body.session_id, body.question, body.company_id)
    return {
        "answer": run.answer,
        "trace_id": run.trace.trace_id,
        "recommendation_id": run.recommendation_id,
        "blocked": run.blocked,
        "llm": p.llm.name,
        "spans": [s.model_dump(mode="json") for s in run.trace.spans],
        "monitor": result.as_dict() if result else None,
    }


@router.get("/recommendations")
def recommendations(p: Platform = Depends(platform), _: Principal = Depends(principal)) -> list[dict[str, Any]]:
    return p.db.all("recommendations")


# ---------------------------------------------------------------------------------------------- seller portal


class OpportunityIn(BaseModel):
    company_name: str = Field(min_length=2, max_length=200)
    registration_no: str = Field(min_length=6, max_length=25)
    sector: str
    country: str
    asking_price_musd: float | None = None
    summary: str = Field(default="", max_length=4000)


@router.post("/seller/opportunities")
def submit(body: OpportunityIn, p: Platform = Depends(platform), who: Principal = Depends(require("seller"))) -> dict[str, Any]:
    return p.portal.submit(who.user_id, **body.model_dump())


@router.get("/seller/opportunities")
def opportunities(p: Platform = Depends(platform), who: Principal = Depends(principal)) -> list[dict[str, Any]]:
    return p.portal.list(who.user_id if who.role == "seller" else None)


class KycIn(BaseModel):
    director_name: str
    id_document_ref: str


@router.post("/seller/opportunities/{opp_id}/verify-identity")
def verify(opp_id: str, body: KycIn, p: Platform = Depends(platform),
           who: Principal = Depends(require("kyc_officer", "deal_lead"))) -> dict[str, Any]:
    try:
        return p.portal.verify_identity(opp_id, who.user_id, body.director_name, body.id_document_ref)
    except (KeyError, PermissionError, WorkflowError) as exc:
        raise _http(exc)


class ApproveIn(BaseModel):
    company_id: str | None = None


@router.post("/seller/opportunities/{opp_id}/approve")
def approve(opp_id: str, body: ApproveIn, p: Platform = Depends(platform),
            who: Principal = Depends(require("deal_lead"))) -> dict[str, Any]:
    try:
        return p.portal.approve(opp_id, who.user_id, who.role, body.company_id)
    except (KeyError, PermissionError, WorkflowError) as exc:
        raise _http(exc)


class NdaIn(BaseModel):
    signer_name: str


@router.post("/seller/opportunities/{opp_id}/accept-nda")
def accept_nda(opp_id: str, body: NdaIn, p: Platform = Depends(platform),
               who: Principal = Depends(require("seller"))) -> dict[str, Any]:
    try:
        return p.portal.accept_nda(opp_id, who.user_id, body.signer_name)
    except (KeyError, PermissionError, WorkflowError) as exc:
        raise _http(exc)


@router.post("/seller/opportunities/{opp_id}/documents")
async def upload(opp_id: str, file: UploadFile = File(...), p: Platform = Depends(platform),
                 who: Principal = Depends(require("seller"))) -> dict[str, Any]:
    data = await file.read()
    try:
        doc, result = p.upload_document(opp_id, who.user_id, file.filename or "upload.pdf", data)
    except (KeyError, PermissionError, WorkflowError) as exc:
        raise _http(exc)
    return {"document": doc, "monitor": result.as_dict()}


@router.get("/documents")
def documents(company_id: str | None = None, p: Platform = Depends(platform), _: Principal = Depends(principal)) -> list[dict[str, Any]]:
    return p.portal.documents(company_id)


@router.post("/recovery/incidents/{incident_id}/replacement-document")
async def replacement_document(incident_id: str, replaces_document_id: str = Form(...), file: UploadFile = File(...),
                               p: Platform = Depends(platform),
                               who: Principal = Depends(require("security_officer"))) -> dict[str, Any]:
    old = p.db.get("documents", replaces_document_id)
    if old is None:
        raise HTTPException(404, "unknown document")
    opp = p.portal.get(old["opportunity_id"])
    data = await file.read()
    try:
        doc, result = p.upload_document(opp["opportunity_id"], opp["seller_id"], file.filename or "replacement.pdf", data,
                                        replaces_document_id=replaces_document_id, security_officer=who.user_id)
    except (KeyError, PermissionError, WorkflowError) as exc:
        raise _http(exc)
    p.audit.record(who.user_id, "investigation.recorded", incident_id, {"replacement_document": doc["document_id"],
                                                                         "replaces": replaces_document_id})
    return {"document": doc, "monitor": result.as_dict()}
