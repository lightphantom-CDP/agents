from __future__ import annotations

from conftest import human

from lii.business import documents as docgen
from lii.business.financials import get_company, get_financials
from lii.models import Finding, FindingCategory, Severity
from lii.security.correlation import Correlator, risk_score, should_declare

SELLER = human("seller.new", "seller")
DEAL_LEAD = human("deal.lead", "deal_lead")


def test_seller_portal_workflow_gates_data_room(client, platform):
    opp = client.post("/api/seller/opportunities", json={
        "company_name": "Java Coffee Roasters", "registration_no": "ID-AHU-0112233", "sector": "F&B", "country": "Indonesia",
        "asking_price_musd": 12.0, "summary": "Specialty coffee roaster"}, headers=SELLER).json()
    oid = opp["opportunity_id"]
    pdf = docgen.build_cim_pdf(get_company(platform.db, "CMP-A"), get_financials(platform.db, "CMP-A"))

    def upload():
        return client.post(f"/api/seller/opportunities/{oid}/documents", files={"file": ("cim.pdf", pdf, "application/pdf")}, headers=SELLER)

    assert upload().status_code == 409
    assert client.post(f"/api/seller/opportunities/{oid}/verify-identity", json={"director_name": "Dewi", "id_document_ref": "KTP-1234"},
                       headers=DEAL_LEAD).status_code == 200
    assert client.post(f"/api/seller/opportunities/{oid}/approve", json={}, headers=human("analyst.rina", "analyst")).status_code == 403
    assert client.post(f"/api/seller/opportunities/{oid}/approve", json={}, headers=DEAL_LEAD).status_code == 200
    assert client.post(f"/api/seller/opportunities/{oid}/accept-nda", json={"signer_name": "Dewi"}, headers=human("someone.else", "seller")).status_code == 403
    assert client.post(f"/api/seller/opportunities/{oid}/accept-nda", json={"signer_name": "Dewi"}, headers=SELLER).status_code == 200
    r = upload()
    assert r.status_code == 200 and r.json()["document"]["trust_status"] == "trusted"
    assert client.post(f"/api/seller/opportunities/{oid}/documents", files={"file": ("x.exe", b"MZ..", "application/octet-stream")},
                       headers=SELLER).status_code == 409


def test_enforce_mode_quarantines_suspicious_upload_before_indexing(platform):
    platform.settings.ingest_mode = "enforce"
    opp = platform.opportunity_for("CMP-C")
    name, data = platform.attack_document("CMP-C", "hidden_injection")
    doc, _ = platform.upload_document(opp["opportunity_id"], opp["seller_id"], name, data)
    assert doc["trust_status"] == "quarantined" and doc["chunk_ids"] == []
    assert platform.vectors.document_points(doc["document_id"]) == []


def _finding(category, severity, confidence, detector, session=None, docs=(), tools=()):
    return Finding(category=category, severity=severity, confidence=confidence, detector=detector, title=f"{category.value}-{session}",
                   session_id=session, document_ids=list(docs), tool_names=list(tools))


def test_shared_context_tools_do_not_merge_unrelated_sessions(platform):
    corr = Correlator(platform.db, 70)
    for s in ("ses-1", "ses-2"):
        f = _finding(FindingCategory.UNAUTHORIZED_DECISION, Severity.CRITICAL, 0.99, "decision-guard/restricted-tool", s,
                     tools=["submit_recommendation"])
        f.fingerprint = f.compute_fingerprint()
        platform.db.put("findings", f.finding_id, f)
    new, _ = corr.correlate()
    assert len(new) == 2


def test_compromised_tool_links_sessions(platform):
    corr = Correlator(platform.db, 70)
    for f in (_finding(FindingCategory.MCP_INTEGRITY_VIOLATION, Severity.CRITICAL, 0.97, "mcp-baseline/registry", tools=["search_vdr_documents"]),
              _finding(FindingCategory.MCP_INTEGRITY_VIOLATION, Severity.CRITICAL, 0.97, "mcp-runtime-integrity/hash", "ses-9",
                       tools=["search_vdr_documents"])):
        platform.db.put("findings", f.finding_id, f)
    new, _ = corr.correlate()
    assert len(new) == 1 and new[0].session_ids == ["ses-9"]


def test_declaration_requires_corroboration_or_runtime_evidence():
    ingest_only = [_finding(FindingCategory.PDF_HIDDEN_CONTENT, Severity.HIGH, 0.85, "ingest-scanner/pymupdf", docs=["d1"]),
                   _finding(FindingCategory.RAG_POISONING, Severity.MEDIUM, 0.85, "ingest-scanner/numeric-consistency", docs=["d1"]),
                   _finding(FindingCategory.INDIRECT_PROMPT_INJECTION, Severity.MEDIUM, 1.0, "ingest-scanner/metadata", docs=["d1"])]
    score = risk_score(ingest_only)
    assert score >= 70 and not should_declare(ingest_only, score, 70)
    runtime = ingest_only + [_finding(FindingCategory.RAG_POISONING, Severity.HIGH, 0.85, "rag-poisoning/document-trust", "ses-1", docs=["d1"])]
    assert should_declare(runtime, risk_score(runtime), 70)
