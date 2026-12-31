export type NavView =
  | "dashboard"
  | "protection-flow"
  | "gateways"
  | "segments"
  | "threat-intel"
  | "live-events"
  | "incidents"
  | "audit-trail"
  | "ml-engine"
  | "model-registry"
  | "policies"
  | "reports";

export interface OverviewResponse {
  kpis: {
    network_gateways_online: number;
    app_waf_sources: number;
    telemetry_events: number;
    open_incidents: number;
    aidre_level: number;
  };
  distribution: Array<{ name: string; normal: number; alerts: number }>;
  sensor_breakdown: {
    total: number;
    suricata: number;
    zeek: number;
    gateway: number;
  };
  live_feed: Array<{
    event_id: string;
    sensor: string;
    event_type: string;
    severity: number;
    src_ip: string;
    dst_ip: string;
    dst_port: number;
    signature: string;
    occurred_at: string;
  }>;
  system_status: {
    active_policy: string;
    hmac_verified: boolean;
    model_name: string;
  };
  counts: {
    gateways: number;
    live_events: number;
    security_incidents: number;
    ml_predictions: number;
    pending_approvals: number;
  };
}

export interface TelemetryEvent {
  event_id: string;
  correlation_id: string;
  sensor: string;
  sensor_source_id: string;
  event_type: string;
  severity: number;
  src_ip: string;
  src_port: string;
  dst_ip: string;
  dst_port: number;
  protocol: string;
  signature: string;
  classification: string;
  advisory_action: string;
  occurred_at: string;
  metadata: {
    http?: {
      method?: string;
      url?: string;
      user_agent?: string;
      matched_rule_ids?: string[];
      unknown_path_burst_count?: number;
      status_code?: number;
      upstream?: string;
    };
  };
  provenance: {
    sensor?: string;
    mode?: string;
    policy?: string;
    hmac_verified?: boolean;
  };
}

export interface MlPrediction {
  prediction_id: string;
  event_id: string;
  occurred_at: string;
  source_badge: string;
  src_ip: string;
  dst_port: number;
  method: string;
  path: string;
  req_per_min: number;
  fail_ratio: number;
  model_name: string;
  anomaly_score: number;
  classification: string;
  advisory_action: string;
}

export interface AiAnalysis {
  engine: string;
  analyzed_at: string;
  attacker_profile: string;
  confidence: number;
  mitre_techniques: string[];
  summary: string;
  observed_targets: string[];
  recommended_action: string;
  mitigation_guidance: string;
}

export interface SecurityIncident {
  incident_key: string;
  correlation_id: string;
  title: string;
  severity: string;
  status: string;
  src_ip: string;
  sensor: string;
  event_count: number;
  first_seen: string;
  last_seen: string;
  ai_status: string;
  ai_analysis: AiAnalysis | null;
}

export interface GatewaySensor {
  id: string;
  name: string;
  kind: string;
  mode: string;
  listen_addr: string;
  upstream: string;
  status: string;
  events_count: number;
  last_heartbeat: string;
}

export interface BlockedIp {
  ip: string;
  reason: string;
  blocked_until: string;
  strike_count: number;
  created_at: string;
}

export interface NetworkSegment {
  id: string;
  name: string;
  cidr: string;
  zone: string;
  risk_tier: string;
  protection_mode: string;
  inspected_ports: string;
}

export interface ThreatIndicator {
  id: string;
  indicator: string;
  indicator_type: string;
  category: string;
  confidence: number;
  source: string;
  first_seen: string;
  active: number;
}

export interface ModelEntry {
  model_id: string;
  name: string;
  version: string;
  algorithm: string;
  sha256: string;
  hmac_signature: string;
  hmac_verified: number;
  active: number;
  trained_samples: number;
  contamination: number;
  created_at: string;
}

export interface PolicyApproval {
  id: string;
  kind: string;
  title: string;
  description: string;
  target: string;
  proposed_action: string;
  status: string;
  requested_by: string;
  created_at: string;
  decided_at: string | null;
}

export interface AuditEntry {
  audit_id: string;
  actor: string;
  action: string;
  target: string;
  outcome: string;
  details: Record<string, unknown>;
  occurred_at: string;
}

export interface SimScenario {
  id: string;
  name: string;
  description: string;
  src_ip: string;
  request_count: number;
}
