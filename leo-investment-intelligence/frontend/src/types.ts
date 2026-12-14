export interface Company {
  company_id: string;
  name: string;
  sector: string;
  country: string;
  asking_price_musd: number;
  acquisition_priority: string;
  risk_score: number;
  valuation_base_musd: number;
  latest_revenue: number;
}

export interface CompanyDetail {
  company: Company;
  analysis: Record<string, string | number | string[] | null>;
  documents: DocumentSummary[];
}

export interface DocumentSummary {
  document_id: string;
  filename: string;
  trust_status: string;
  uploaded_by: string;
  created_at: string;
  sha256: string;
}

export interface Session {
  session_id: string;
  user_id: string;
  role: string;
  assigned_company_ids: string[];
  status: string;
}

export interface AskResponse {
  answer: string;
  trace_id: string;
  blocked: boolean;
  llm: string;
  monitor: { findings: Finding[]; new_incidents: Incident[]; updated_incidents: Incident[] } | null;
}

export interface Finding {
  finding_id: string;
  category: string;
  severity: string;
  confidence: number;
  detector: string;
  title: string;
  description: string;
  incident_id: string | null;
  company_id: string | null;
  document_ids: string[];
  tool_names: string[];
}

export interface Incident {
  incident_id: string;
  title: string;
  status: string;
  severity: string;
  risk_score: number;
  categories: string[];
  session_ids: string[];
  document_ids: string[];
  tool_names: string[];
  company_ids: string[];
  summary: string;
  created_at: string;
}

export interface Control {
  control_id: string;
  incident_id: string;
  control_type: string;
  target: string;
  reason: string;
  active: boolean;
  permanent: boolean;
  created_by: string;
  lifted_by: string | null;
}

export interface PlatformAction {
  action_id: string;
  capability: string;
  target: string;
  status: string;
  detail: string;
  runbook: string;
}

export interface ValidationCheck {
  name: string;
  passed: boolean;
  detail: string;
}

export interface RecoveryPlan {
  recovery_id: string;
  status: string;
  requested_by: string;
  approved_by: string | null;
  replacement_documents: Record<string, string>;
  checks: ValidationCheck[];
}

export interface IncidentDetail {
  incident: Incident;
  findings: Finding[];
  controls: Control[];
  platform_actions: PlatformAction[];
  recovery_plans: RecoveryPlan[];
  affected_sessions: Session[];
  unaffected_sessions: { total: number; active: number };
  documents: DocumentSummary[];
}

export interface Overview {
  incidents_by_status: Record<string, number>;
  findings_by_category: Record<string, number>;
  watchlist_findings: number;
  sessions_by_status: Record<string, number>;
  documents_by_trust: Record<string, number>;
  active_controls: Control[];
  siem: { events: number; delivered: number; failed: number; transports: string[] };
  ledger: { valid: boolean; entries: number; head: string };
  open_incidents: Incident[];
}

export interface Tool {
  name: string;
  server: string;
  version: string;
  sha256: string;
  disabled_by_incident: string | null;
  agent_allowed: boolean;
}

export interface Opportunity {
  opportunity_id: string;
  company_name: string;
  company_id: string | null;
  registration_no: string;
  sector: string;
  country: string;
  asking_price_musd: number | null;
  status: string;
  seller_id: string;
  vdr_id: string | null;
  history: { status: string; by: string; at: string }[];
}

export interface LedgerEntry {
  entry_id: string;
  seq: number;
  ts: string;
  actor: string;
  action: string;
  subject: string;
  nist: string[];
  entry_hash: string;
}

export interface NistOutcome {
  id: string;
  framework: string;
  outcome: string;
  evidence_count: number;
  actions: string[];
  status: string;
}

export interface NistReport {
  statement: string;
  outcomes: NistOutcome[];
  out_of_scope: string[];
  ledger: { valid: boolean; entries: number; head: string };
}

export interface SiemRecord {
  id: string;
  created_at: string;
  delivered: boolean;
  attempts: number;
  event: { lii: { event_type: string; category: string; level: number; event_id: string; [key: string]: unknown } };
}
