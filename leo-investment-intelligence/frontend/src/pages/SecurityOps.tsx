import { useState } from "react";
import { ApiError, Persona, fmt, post, short } from "../api";
import { useApi } from "../hooks";
import { Badge, Card, Counts, Empty, ErrorBanner, Stat, severityTone } from "../components";
import type { Finding, Incident, IncidentDetail, Overview, RecoveryPlan, Tool } from "../types";

const SECURITY_ROLES = ["security_officer", "admin"];

export function SecurityOps({ persona }: { persona: Persona }) {
  const overview = useApi<Overview>(persona, "/security/overview");
  const incidents = useApi<Incident[]>(persona, "/security/incidents");
  const tools = useApi<Tool[]>(persona, "/security/tools");
  const watch = useApi<Finding[]>(persona, "/security/findings?watchlist=true");
  const [selected, setSelected] = useState<string | null>(null);
  const detail = useApi<IncidentDetail>(persona, selected ? `/security/incidents/${selected}` : null, [selected]);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const canAct = SECURITY_ROLES.includes(persona.role);

  async function run(label: string, fn: () => Promise<unknown>) {
    setMessage(null);
    setError(null);
    try {
      await fn();
      setMessage(`${label} completed.`);
      await Promise.all([overview.reload(), incidents.reload(), detail.reload(), tools.reload()]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : String(err));
    }
  }

  async function liftControl(controlId: string) {
    const reason = window.prompt("Reason for lifting this control (recorded in the audit ledger):");
    if (!reason) return;
    await run("Control lifted", () => post(persona, `/response/controls/${controlId}/lift`, { reason }));
  }

  async function approvePlan(plan: RecoveryPlan) {
    await run("Recovery approved", () => post(persona, `/recovery/plans/${plan.recovery_id}/approve`));
  }

  async function validatePlan(plan: RecoveryPlan) {
    await run("Recovery validated", () => post(persona, `/recovery/plans/${plan.recovery_id}/validate`));
  }

  async function regression(companyIds: string[]) {
    await run("Security regression gate", () => post(persona, "/recovery/regression", { company_ids: companyIds }));
  }

  return (
    <div className="stack">
      {!canAct && <div className="notice">Read-only view. Containment, lifting controls and recovery require a security officer.</div>}
      <ErrorBanner message={error} />
      {message && <div className="notice ok">{message}</div>}

      <div className="stats">
        <Stat label="Open or contained incidents" value={overview.data?.open_incidents.length ?? "-"} tone={(overview.data?.open_incidents.length ?? 0) > 0 ? "bad" : "ok"} />
        <Stat label="Active containment controls" value={overview.data?.active_controls.length ?? "-"} />
        <Stat label="Watchlist findings" value={overview.data?.watchlist_findings ?? "-"} />
        <Stat
          label="SIEM events delivered"
          value={overview.data ? `${overview.data.siem.delivered}/${overview.data.siem.events}` : "-"}
          tone={overview.data && overview.data.siem.failed > 0 ? "warn" : "ok"}
        />
        <Stat label="Audit ledger" value={overview.data ? (overview.data.ledger.valid ? "Verified" : "BROKEN") : "-"} tone={overview.data?.ledger.valid === false ? "bad" : "ok"} />
      </div>

      <div className="grid two">
        <Card title="Incidents">
          <ErrorBanner message={incidents.error} />
          {incidents.data && incidents.data.length === 0 && <Empty>No incidents declared.</Empty>}
          <table>
            <thead>
              <tr>
                <th>Incident</th>
                <th>Severity</th>
                <th>Status</th>
                <th>Risk</th>
              </tr>
            </thead>
            <tbody>
              {incidents.data?.map((i) => (
                <tr key={i.incident_id} className={selected === i.incident_id ? "selected-row" : ""} onClick={() => setSelected(i.incident_id)}>
                  <td>
                    <div>{i.title}</div>
                    <div className="small muted">{i.incident_id}</div>
                  </td>
                  <td>
                    <Badge tone={severityTone(i.severity)}>{i.severity}</Badge>
                  </td>
                  <td>{i.status}</td>
                  <td>{fmt(i.risk_score)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>

        <Card title="Finding categories">
          <Counts data={overview.data?.findings_by_category} />
          <h3>Sessions</h3>
          <Counts data={overview.data?.sessions_by_status} />
          <h3>Documents by trust</h3>
          <Counts data={overview.data?.documents_by_trust} />
          <h3>Regression gate</h3>
          <p className="small muted">Runs the security regression suite against the agent for the selected companies.</p>
          <button disabled={!canAct} onClick={() => regression(["CMP-A", "CMP-B", "CMP-C"])}>
            Run regression on all targets
          </button>
        </Card>
      </div>

      {selected && detail.data && (
        <IncidentPanel
          d={detail.data}
          canAct={canAct}
          onLift={liftControl}
          onValidate={validatePlan}
          onApprove={approvePlan}
          onRegression={regression}
          onFalsePositive={(id) => {
            const reason = window.prompt("Reason for marking as false positive:");
            if (reason) void run("Marked as false positive", () => post(persona, `/security/incidents/${id}/false-positive`, { reason }));
          }}
        />
      )}
      <ErrorBanner message={detail.error} />

      <div className="grid two">
        <Card title="Agent Studio tool catalog">
          <table>
            <thead>
              <tr>
                <th>Tool</th>
                <th>Hash</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {tools.data?.map((t) => (
                <tr key={t.name}>
                  <td>
                    {t.name}
                    <div className="small muted">{t.server}</div>
                  </td>
                  <td>
                    <code>{short(t.sha256, 10)}</code>
                  </td>
                  <td>
                    {t.disabled_by_incident ? <Badge tone="bad">disabled</Badge> : t.agent_allowed ? <Badge tone="ok">allowed</Badge> : <Badge>restricted</Badge>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>

        <Card title="Watchlist (ingest-only findings)">
          <p className="small muted">Findings that have not yet been correlated into an incident. They are kept for review, not auto-contained.</p>
          {watch.data && watch.data.length === 0 && <Empty>Nothing on the watchlist.</Empty>}
          <ul className="flags">
            {watch.data?.slice(0, 12).map((f) => (
              <li key={f.finding_id}>
                <Badge tone={severityTone(f.severity)}>{f.severity}</Badge> {f.title}
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </div>
  );
}

function IncidentPanel({
  d,
  canAct,
  onLift,
  onValidate,
  onApprove,
  onRegression,
  onFalsePositive,
}: {
  d: IncidentDetail;
  canAct: boolean;
  onLift: (controlId: string) => void;
  onValidate: (plan: RecoveryPlan) => void;
  onApprove: (plan: RecoveryPlan) => void;
  onRegression: (companyIds: string[]) => void;
  onFalsePositive: (incidentId: string) => void;
}) {
  const i = d.incident;
  return (
    <Card
      title={`${i.title}`}
      action={
        <div className="row">
          <Badge tone={severityTone(i.severity)}>{i.severity}</Badge>
          <Badge>{i.status}</Badge>
        </div>
      }
    >
      <p>{i.summary}</p>
      <div className="grid three">
        <div>
          <h3>Affected scope</h3>
          <ul className="flags">
            <li>Sessions revoked: {d.affected_sessions.map((s) => s.session_id).join(", ") || "-"}</li>
            <li>
              Unaffected sessions still active: {d.unaffected_sessions.active} of {d.unaffected_sessions.total}
            </li>
            <li>Documents: {d.documents.map((x) => x.filename).join(", ") || "-"}</li>
            <li>Tools: {i.tool_names.join(", ") || "-"}</li>
          </ul>
        </div>
        <div>
          <h3>Containment controls</h3>
          {d.controls.length === 0 && <Empty>No controls.</Empty>}
          <ul className="flags">
            {d.controls.map((c) => (
              <li key={c.control_id}>
                <Badge tone={c.active ? "bad" : "ok"}>{c.active ? "active" : "lifted"}</Badge> {c.control_type} on <code>{short(c.target, 18)}</code>
                {c.active && canAct && (
                  <button className="link" onClick={() => onLift(c.control_id)}>
                    lift
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h3>AWC platform actions</h3>
          {d.platform_actions.length === 0 && <Empty>None recorded.</Empty>}
          <ul className="flags">
            {d.platform_actions.map((a) => (
              <li key={a.action_id}>
                <Badge tone={a.status === "executed" ? "ok" : a.status === "failed" ? "bad" : "warn"}>{a.status}</Badge> {a.capability}
                {a.status === "manual_required" && <div className="small">Runbook: {a.runbook}</div>}
              </li>
            ))}
          </ul>
        </div>
      </div>

      <h3>Findings</h3>
      <table>
        <thead>
          <tr>
            <th>Severity</th>
            <th>Category</th>
            <th>Detector</th>
            <th>Finding</th>
          </tr>
        </thead>
        <tbody>
          {d.findings.map((f) => (
            <tr key={f.finding_id}>
              <td>
                <Badge tone={severityTone(f.severity)}>{f.severity}</Badge>
              </td>
              <td>{f.category}</td>
              <td>
                <code>{f.detector}</code>
              </td>
              <td>
                {f.title}
                <div className="small muted">confidence {fmt(f.confidence)}</div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <h3>Recovery</h3>
      {d.recovery_plans.length === 0 && <Empty>No recovery plan yet. Plans are created with POST /api/recovery/incidents/:incident_id/plans, naming the replacement documents or tools.</Empty>}
      {d.recovery_plans.map((p) => (
        <div key={p.recovery_id} className="plan">
          <div className="row between">
            <span>
              <code>{p.recovery_id}</code> <Badge>{p.status}</Badge> requested by {p.requested_by}
              {p.approved_by ? `, approved by ${p.approved_by}` : ""}
            </span>
            {canAct && (
              <div className="row">
                <button onClick={() => onValidate(p)}>Validate</button>
                <button className="primary" onClick={() => onApprove(p)}>
                  Approve (second officer)
                </button>
              </div>
            )}
          </div>
          <ul className="checks">
            {p.checks.map((c) => (
              <li key={c.name} className={c.passed ? "pass" : "fail"}>
                {c.passed ? "PASS" : "FAIL"} {c.name}: {c.detail}
              </li>
            ))}
          </ul>
        </div>
      ))}

      <div className="row">
        <button disabled={!canAct} onClick={() => onRegression(d.incident.company_ids)}>
          Run regression for affected companies
        </button>
        <button disabled={!canAct} className="danger" onClick={() => onFalsePositive(i.incident_id)}>
          Mark false positive
        </button>
      </div>
    </Card>
  );
}


