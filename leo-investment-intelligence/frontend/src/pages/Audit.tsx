import { Persona } from "../api";
import { useApi } from "../hooks";
import { Badge, Card, Empty, ErrorBanner, Stat } from "../components";
import { short } from "../api";
import type { LedgerEntry, NistReport, SiemRecord } from "../types";

export function Audit({ persona }: { persona: Persona }) {
  const report = useApi<NistReport>(persona, "/audit/nist-report");
  const ledger = useApi<LedgerEntry[]>(persona, "/audit/ledger?limit=40");
  const siem = useApi<SiemRecord[]>(persona, "/siem/outbox?limit=40");

  return (
    <div className="stack">
      <div className="stats">
        <Stat
          label="Hash-chained ledger"
          value={report.data ? (report.data.ledger.valid ? "Valid" : "Broken") : "-"}
          tone={report.data?.ledger.valid === false ? "bad" : "ok"}
        />
        <Stat label="Ledger entries" value={report.data?.ledger.entries ?? "-"} />
        <Stat
          label="NIST outcomes evidenced"
          value={
            report.data
              ? `${report.data.outcomes.filter((o) => o.status === "evidenced").length} / ${report.data.outcomes.length}`
              : "-"
          }
        />
      </div>
      <ErrorBanner message={report.error} />

      <Card title="NIST AI RMF 1.0 and CSF 2.0 evidence">
        <p className="small muted">{report.data?.statement}</p>
        {report.data && report.data.outcomes.length === 0 && <Empty>No evidence recorded yet.</Empty>}
        <table>
          <thead>
            <tr>
              <th>Outcome</th>
              <th>Framework</th>
              <th>Description</th>
              <th>Evidence</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {report.data?.outcomes.map((o) => (
              <tr key={o.id}>
                <td>
                  <code>{o.id}</code>
                </td>
                <td>{o.framework}</td>
                <td>{o.outcome}</td>
                <td>{o.evidence_count}</td>
                <td>
                  <Badge tone={o.status === "evidenced" ? "ok" : "info"}>{o.status}</Badge>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <div className="grid two">
        <Card title="Audit ledger (latest)">
          <ErrorBanner message={ledger.error} />
          <table>
            <thead>
              <tr>
                <th>Time</th>
                <th>Actor</th>
                <th>Action</th>
                <th>Hash</th>
              </tr>
            </thead>
            <tbody>
              {ledger.data?.map((e) => (
                <tr key={e.entry_id}>
                  <td className="small">{e.ts.replace("T", " ").slice(0, 19)}</td>
                  <td>{e.actor}</td>
                  <td>
                    {e.action}
                    <div className="small muted">{e.nist.slice(0, 4).join(", ")}</div>
                  </td>
                  <td>
                    <code>{short(e.entry_hash, 10)}</code>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>

        <Card title="SIEM outbox (Wazuh)">
          <ErrorBanner message={siem.error} />
          {siem.data && siem.data.length === 0 && <Empty>No events forwarded yet.</Empty>}
          <table>
            <thead>
              <tr>
                <th>Time</th>
                <th>Event</th>
                <th>Level</th>
                <th>Delivery</th>
              </tr>
            </thead>
            <tbody>
              {siem.data?.map((rec) => (
                <tr key={rec.id}>
                  <td className="small">{rec.created_at.replace("T", " ").slice(0, 19)}</td>
                  <td>
                    {rec.event.lii.event_type}
                    <div className="small muted">{rec.event.lii.category}</div>
                  </td>
                  <td>{rec.event.lii.level}</td>
                  <td>
                    <Badge tone={rec.delivered ? "ok" : "warn"}>{rec.delivered ? "delivered" : "pending"}</Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      </div>
    </div>
  );
}
