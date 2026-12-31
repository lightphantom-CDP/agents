import { FormEvent, useState } from "react";
import { ApiError, Persona, api, post } from "../api";
import { useApi } from "../hooks";
import { Badge, Card, Empty, ErrorBanner } from "../components";
import type { Opportunity } from "../types";

const STEPS = ["submitted", "identity_verified", "approved", "nda_accepted"];

export function SellerPortal({ persona }: { persona: Persona }) {
  const opps = useApi<Opportunity[]>(persona, "/seller/opportunities");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function run(label: string, fn: () => Promise<unknown>) {
    setMessage(null);
    setError(null);
    try {
      await fn();
      setMessage(`${label} completed.`);
      await opps.reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err));
    }
  }

  return (
    <div className="stack">
      <div className="notice">
        Simulated seller workflow: submit, KYC check, deal lead approval, NDA, then document upload. Every upload is inspected
        before it is indexed for the analyst agent.
      </div>
      <ErrorBanner message={error} />
      {message && <div className="notice ok">{message}</div>}

      {persona.role === "seller" && (
        <Card title="Submit an opportunity">
          <SubmitForm onSubmit={(body) => run("Opportunity submitted", () => post(persona, "/seller/opportunities", body))} />
        </Card>
      )}

      <Card title={persona.role === "seller" ? "Your opportunities" : "Opportunities"}>
        {opps.data && opps.data.length === 0 && <Empty>No opportunities yet.</Empty>}
        {opps.data?.map((o) => (
          <div key={o.opportunity_id} className="opportunity">
            <div className="row between">
              <div>
                <strong>{o.company_name}</strong> <span className="muted small">{o.registration_no} · {o.sector}, {o.country}</span>
              </div>
              <Badge tone={o.status === "nda_accepted" ? "ok" : "info"}>{o.status}</Badge>
            </div>
            <ol className="steps">
              {STEPS.map((s) => (
                <li key={s} className={STEPS.indexOf(s) <= STEPS.indexOf(o.status) ? "done" : ""}>
                  {s.replace(/_/g, " ")}
                </li>
              ))}
            </ol>
            <div className="row">
              {persona.role === "kyc_officer" && o.status === "submitted" && (
                <KycForm onSubmit={(body) => run("Identity verified", () => post(persona, `/seller/opportunities/${o.opportunity_id}/verify-identity`, body))} />
              )}
              {persona.role === "deal_lead" && o.status === "identity_verified" && (
                <button className="primary" onClick={() => run("Approved for data room", () => post(persona, `/seller/opportunities/${o.opportunity_id}/approve`, {}))}>
                  Approve for data room access
                </button>
              )}
              {persona.role === "seller" && o.status === "approved" && (
                <button className="primary" onClick={() => run("NDA accepted", () => post(persona, `/seller/opportunities/${o.opportunity_id}/accept-nda`, { signer_name: persona.label.replace("Seller: ", "") }))}>
                  Accept NDA (LII-NDA-2026-01)
                </button>
              )}
              {persona.role === "seller" && o.status === "nda_accepted" && <UploadForm opportunityId={o.opportunity_id} persona={persona} onDone={(l) => run(l, async () => undefined)} />}
            </div>
          </div>
        ))}
      </Card>
    </div>
  );
}

function SubmitForm({ onSubmit }: { onSubmit: (body: Record<string, unknown>) => void }) {
  const [form, setForm] = useState({ company_name: "", registration_no: "", sector: "", country: "Indonesia", asking_price_musd: "", summary: "" });
  function submit(e: FormEvent) {
    e.preventDefault();
    onSubmit({ ...form, asking_price_musd: form.asking_price_musd ? Number(form.asking_price_musd) : null });
  }
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });
  return (
    <form className="grid three form" onSubmit={submit}>
      <label>Company name<input value={form.company_name} onChange={set("company_name")} required minLength={2} /></label>
      <label>Registration number<input value={form.registration_no} onChange={set("registration_no")} required minLength={6} /></label>
      <label>Sector<input value={form.sector} onChange={set("sector")} required /></label>
      <label>Country<input value={form.country} onChange={set("country")} required /></label>
      <label>Asking price (USD m)<input type="number" min="0" step="0.1" value={form.asking_price_musd} onChange={set("asking_price_musd")} /></label>
      <label className="wide">Summary<textarea value={form.summary} onChange={set("summary")} rows={2} /></label>
      <button className="primary">Submit</button>
    </form>
  );
}

function KycForm({ onSubmit }: { onSubmit: (body: Record<string, string>) => void }) {
  const [director, setDirector] = useState("");
  const [doc, setDoc] = useState("");
  return (
    <form
      className="row"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit({ director_name: director, id_document_ref: doc });
      }}
    >
      <input placeholder="Director name" value={director} onChange={(e) => setDirector(e.target.value)} required minLength={3} />
      <input placeholder="ID document reference" value={doc} onChange={(e) => setDoc(e.target.value)} required minLength={4} />
      <button>Verify identity</button>
    </form>
  );
}

function UploadForm({ opportunityId, persona, onDone }: { opportunityId: string; persona: Persona; onDone: (label: string) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<string | null>(null);
  async function upload(e: FormEvent) {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    try {
      const body = new FormData();
      body.append("file", file);
      const res = await api<{ document: { filename: string; trust_status: string } }>(persona, `/seller/opportunities/${opportunityId}/documents`, {
        method: "POST",
        body,
      });
      setResult(`${res.document.filename}: ${res.document.trust_status}`);
      onDone("Document uploaded");
    } catch (err) {
      setResult(err instanceof ApiError ? err.message : "Upload not accepted.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="row" onSubmit={upload}>
      <input type="file" accept="application/pdf" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
      <button disabled={!file || busy}>{busy ? "Uploading..." : "Upload PDF"}</button>
      {result && <span className="small">{result}</span>}
    </form>
  );
}
