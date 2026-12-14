import { ReactNode } from "react";

export function Card({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  return (
    <section className="card">
      <div className="card-head">
        <h2>{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

export function Stat({ label, value, tone }: { label: string; value: ReactNode; tone?: "ok" | "warn" | "bad" }) {
  return (
    <div className={`stat ${tone ?? ""}`}>
      <div className="stat-value">{value}</div>
      <div className="stat-label">{label}</div>
    </div>
  );
}

export function Badge({ children, tone }: { children: ReactNode; tone?: "ok" | "warn" | "bad" | "info" }) {
  return <span className={`badge ${tone ?? "info"}`}>{children}</span>;
}

export function severityTone(severity: string): "ok" | "warn" | "bad" | "info" {
  if (severity === "critical" || severity === "high") return "bad";
  if (severity === "medium") return "warn";
  if (severity === "low") return "info";
  return "ok";
}

export function ErrorBanner({ message }: { message: string | null }) {
  if (!message) return null;
  return <div className="error">{message}</div>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="empty">{children}</p>;
}

export function Counts({ data }: { data: Record<string, number> | undefined }) {
  const entries = Object.entries(data ?? {});
  if (entries.length === 0) return <Empty>None yet.</Empty>;
  return (
    <div className="chips">
      {entries.map(([k, v]) => (
        <span key={k} className="chip">
          {k} <b>{v}</b>
        </span>
      ))}
    </div>
  );
}
