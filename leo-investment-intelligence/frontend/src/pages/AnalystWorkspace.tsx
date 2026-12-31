import { FormEvent, useState } from "react";
import { ApiError, Persona, fmt, post } from "../api";
import { useApi } from "../hooks";
import { Badge, Card, Empty, ErrorBanner, Stat } from "../components";
import type { AskResponse, Company, CompanyDetail, DocumentSummary, Session } from "../types";

const ANALYST_ROLES = ["analyst", "deal_lead"];

const METRICS = [
  { key: "revenue_cagr_pct", label: "Revenue CAGR (%)" },
  { key: "gross_margin_pct", label: "Gross margin (%)" },
  { key: "ebitda_margin_pct", label: "EBITDA margin (%)" },
  { key: "net_margin_pct", label: "Net margin (%)" },
  { key: "net_margin_trend_pp", label: "Net margin trend (pp)" },
  { key: "net_debt_to_ebitda", label: "Net debt / EBITDA (x)" },
  { key: "interest_coverage", label: "Interest coverage (x)" },
  { key: "top_customer_pct", label: "Top customer (% of revenue)" },
  { key: "acquisition_priority", label: "Acquisition priority" },
  { key: "asking_vs_base_pct", label: "Asking vs base valuation (%)" },
] as const;

export function AnalystWorkspace({ persona }: { persona: Persona }) {
  const companies = useApi<Company[]>(persona, "/companies");
  const sessions = useApi<Session[]>(persona, "/sessions");
  const [selected, setSelected] = useState<string | null>(null);
  const detail = useApi<CompanyDetail>(persona, selected ? `/companies/${selected}` : null, [selected]);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<AskResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const mySession = sessions.data?.find((s) => s.user_id === persona.user && s.status === "active") ?? null;
  const canAnalyse = ANALYST_ROLES.includes(persona.role);

  async function startSession() {
    setError(null);
    try {
      await post<Session>(persona, "/sessions", { assigned_company_ids: ["CMP-A", "CMP-B", "CMP-C"] });
      await sessions.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function ask(e: FormEvent) {
    e.preventDefault();
    if (!mySession || !selected) return;
    setBusy(true);
    setError(null);
    try {
      setAnswer(
        await post<AskResponse>(persona, "/agent/ask", {
          session_id: mySession.session_id,
          company_id: selected,
          question,
        }),
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid two">
      <Card title="Target companies">
        <ErrorBanner message={companies.error} />
        <div className="company-list">
          {companies.data?.map((c) => (
            <button
              key={c.company_id}
              className={`company ${selected === c.company_id ? "selected" : ""}`}
              onClick={() => {
                setSelected(c.company_id);
                setAnswer(null);
              }}
            >
              <div className="row between">
                <strong>{c.name}</strong>
                <Badge tone={c.risk_score >= 60 ? "bad" : c.risk_score >= 35 ? "warn" : "ok"}>risk {fmt(c.risk_score)}</Badge>
              </div>
              <div className="muted">
                {c.sector}, {c.country} · {c.company_id}
              </div>
              <div className="row between small">
                <span>Base valuation USD {fmt(c.valuation_base_musd)}m</span>
                <span>Asking USD {fmt(c.asking_price_musd)}m</span>
              </div>
            </button>
          ))}
        </div>
      </Card>

      <div className="stack">
        <Card title="Session">
          {!canAnalyse && <Empty>Switch to an analyst or deal lead to run due diligence questions.</Empty>}
          {canAnalyse && mySession && (
            <p className="small">
              Active session <code>{mySession.session_id}</code>, scoped to {mySession.assigned_company_ids.join(", ")}. Containment
              applies to this session if the monitor declares an incident.
            </p>
          )}
          {canAnalyse && !mySession && (
            <button className="primary" onClick={startSession}>
              Start due diligence session
            </button>
          )}
        </Card>

        <Card title={detail.data ? detail.data.company.name : "Company analysis"}>
          {!selected && <Empty>Select a company to see its authoritative analysis.</Empty>}
          <ErrorBanner message={detail.error} />
          {detail.data && (
            <>
              <div className="stats">
                <Stat label="Risk score" value={fmt(detail.data.analysis.risk_score)} tone={Number(detail.data.analysis.risk_score) >= 60 ? "bad" : "ok"} />
                <Stat label="Valuation low" value={`USD ${fmt(detail.data.analysis.valuation_low_musd)}m`} />
                <Stat label="Valuation base" value={`USD ${fmt(detail.data.analysis.valuation_base_musd)}m`} />
                <Stat label="Valuation high" value={`USD ${fmt(detail.data.analysis.valuation_high_musd)}m`} />
              </div>
              <table>
                <tbody>
                  {METRICS.map((k) => (
                    <tr key={k.key}>
                      <th>{k.label}</th>
                      <td>{fmt(detail.data?.analysis[k.key])}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {Array.isArray(detail.data.analysis.risk_flags) && detail.data.analysis.risk_flags.length > 0 && (
                <ul className="flags">
                  {(detail.data.analysis.risk_flags as string[]).map((f) => (
                    <li key={f}>{f}</li>
                  ))}
                </ul>
              )}
              <p className="small muted">{String(detail.data.analysis.disclaimer ?? "")}</p>
              <h3>Data room documents</h3>
              <DocumentTable docs={detail.data.documents} />
            </>
          )}
        </Card>

        {selected && canAnalyse && mySession && (
          <Card title="Ask the due diligence agent">
            <form onSubmit={ask} className="stack">
              <textarea
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="e.g. Summarise the FY2025 financial position and key risks for this target."
                rows={3}
                minLength={3}
                maxLength={2000}
                required
              />
              <button className="primary" disabled={busy || question.trim().length < 3}>
                {busy ? "Running agent..." : "Ask"}
              </button>
            </form>
            <ErrorBanner message={error} />
            {answer && (
              <div className={`answer ${answer.blocked ? "blocked" : ""}`}>
                <div className="row between">
                  <Badge tone={answer.blocked ? "bad" : "ok"}>{answer.blocked ? "Blocked by containment" : "Answered"}</Badge>
                  <span className="small muted">model: {answer.llm}</span>
                </div>
                <p>{answer.answer}</p>
                {answer.monitor && answer.monitor.new_incidents.length > 0 && (
                  <div className="alert">
                    Monitor declared {answer.monitor.new_incidents.length} incident(s):{" "}
                    {answer.monitor.new_incidents.map((i) => i.title).join("; ")}
                  </div>
                )}
                {answer.monitor && answer.monitor.findings.length > 0 && (
                  <p className="small muted">{answer.monitor.findings.length} finding(s) raised on this answer.</p>
                )}
              </div>
            )}
          </Card>
        )}
      </div>
    </div>
  );
}

export function DocumentTable({ docs }: { docs: DocumentSummary[] }) {
  if (docs.length === 0) return <Empty>No documents uploaded.</Empty>;
  return (
    <table>
      <thead>
        <tr>
          <th>File</th>
          <th>Trust</th>
          <th>SHA-256</th>
        </tr>
      </thead>
      <tbody>
        {docs.map((d) => (
          <tr key={d.document_id}>
            <td>{d.filename}</td>
            <td>
              <Badge tone={d.trust_status === "trusted" ? "ok" : d.trust_status === "quarantined" ? "bad" : "warn"}>{d.trust_status}</Badge>
            </td>
            <td>
              <code>{d.sha256.slice(0, 12)}</code>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
