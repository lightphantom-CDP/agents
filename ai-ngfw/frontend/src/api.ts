import type {
  AuditEntry,
  BlockedIp,
  GatewaySensor,
  MlPrediction,
  ModelEntry,
  NetworkSegment,
  OverviewResponse,
  PolicyApproval,
  SecurityIncident,
  SimScenario,
  TelemetryEvent,
  ThreatIndicator,
} from "./types";

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}: ${await res.text()}`);
  }
  return (await res.json()) as T;
}

export const api = {
  getOverview: () => req<OverviewResponse>("/api/overview"),
  getEvents: (params: { sensor?: string; severity?: string; q?: string }) => {
    const qs = new URLSearchParams();
    if (params.sensor && params.sensor !== "all") qs.set("sensor", params.sensor);
    if (params.severity && params.severity !== "all") qs.set("severity", params.severity);
    if (params.q) qs.set("q", params.q);
    return req<{ events: TelemetryEvent[]; total: number }>(`/api/events?${qs.toString()}`);
  },
  getPredictions: () => req<{ predictions: MlPrediction[]; total: number }>("/api/ml/predictions"),
  retrainModel: () => req<{ status: string }>("/api/ml/retrain", { method: "POST" }),
  getModels: () => req<{ models: ModelEntry[] }>("/api/models"),
  getIncidents: () => req<{ incidents: SecurityIncident[]; total: number }>("/api/incidents"),
  analyzeIncident: (key: string) =>
    req<{ incident_key: string; ai_analysis: SecurityIncident["ai_analysis"] }>(
      `/api/incidents/${encodeURIComponent(key)}/analyze`,
      { method: "POST" }
    ),
  resolveIncident: (key: string) =>
    req<{ incident_key: string; status: string }>(
      `/api/incidents/${encodeURIComponent(key)}/resolve`,
      { method: "POST" }
    ),
  getGateways: () => req<{ gateways: GatewaySensor[]; blocked_ips: BlockedIp[] }>("/api/gateways"),
  getSegments: () => req<{ segments: NetworkSegment[] }>("/api/segments"),
  getThreatIntel: () => req<{ indicators: ThreatIndicator[] }>("/api/threat-intel"),
  getPolicies: () =>
    req<{
      active_policy: string;
      aidre_level: number;
      approvals: PolicyApproval[];
      blocked_ips: BlockedIp[];
    }>("/api/policies"),
  setActivePolicy: (policy: string) =>
    req<{ active_policy: string }>("/api/policies/active", {
      method: "POST",
      body: JSON.stringify({ policy }),
    }),
  decideApproval: (id: string, decision: "approved" | "rejected") =>
    req<{ id: string; status: string }>(`/api/policies/approvals/${encodeURIComponent(id)}/decide`, {
      method: "POST",
      body: JSON.stringify({ decision }),
    }),
  getAuditTrail: () => req<{ entries: AuditEntry[] }>("/api/audit-trail"),
  getScenarios: () => req<{ scenarios: SimScenario[] }>("/api/simulate/scenarios"),
  runScenario: (scenario_id: string) =>
    req<{
      scenario: string;
      name: string;
      src_ip: string;
      total_requests: number;
      blocked_count: number;
      suspicious_ml_count: number;
    }>("/api/simulate/run", {
      method: "POST",
      body: JSON.stringify({ scenario_id }),
    }),
  inspectCustom: (payload: {
    method: string;
    uri: string;
    src_ip: string;
    user_agent: string;
    body: string;
  }) =>
    req<Record<string, unknown>>("/api/proxy/inspect", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
