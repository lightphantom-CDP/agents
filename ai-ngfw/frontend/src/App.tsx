import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Brain,
  CheckCircle2,
  ChevronDown,
  Cpu,
  Download,
  FileText,
  Globe,
  Layers,
  Lock,
  Network,
  Play,
  RefreshCw,
  Search,
  Server,
  Settings,
  Shield,
  ShieldAlert,
  Sparkles,
  X,
} from "lucide-react";
import { api } from "./api";
import type {
  AuditEntry,
  BlockedIp,
  GatewaySensor,
  MlPrediction,
  ModelEntry,
  NetworkSegment,
  NavView,
  OverviewResponse,
  PolicyApproval,
  SecurityIncident,
  SimScenario,
  TelemetryEvent,
  ThreatIndicator,
} from "./types";

export default function App() {
  const [view, setView] = useState<NavView>("dashboard");
  const [intelOpen, setIntelOpen] = useState(true);
  const [loading, setLoading] = useState(false);

  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [events, setEvents] = useState<TelemetryEvent[]>([]);
  const [selectedEvent, setSelectedEvent] = useState<TelemetryEvent | null>(null);
  const [sensorFilter, setSensorFilter] = useState("all");
  const [sevFilter, setSevFilter] = useState("all");
  const [eventQuery, setEventQuery] = useState("");

  const [predictions, setPredictions] = useState<MlPrediction[]>([]);
  const [predTotal, setPredTotal] = useState(0);
  const [incidents, setIncidents] = useState<SecurityIncident[]>([]);
  const [selectedIncident, setSelectedIncident] = useState<SecurityIncident | null>(null);
  const [analyzingKey, setAnalyzingKey] = useState<string | null>(null);

  const [gateways, setGateways] = useState<GatewaySensor[]>([]);
  const [blockedIps, setBlockedIps] = useState<BlockedIp[]>([]);
  const [segments, setSegments] = useState<NetworkSegment[]>([]);
  const [indicators, setIndicators] = useState<ThreatIndicator[]>([]);
  const [models, setModels] = useState<ModelEntry[]>([]);
  const [approvals, setApprovals] = useState<PolicyApproval[]>([]);
  const [auditEntries, setAuditEntries] = useState<AuditEntry[]>([]);

  const [scenarios, setScenarios] = useState<SimScenario[]>([]);
  const [simModalOpen, setSimModalOpen] = useState(false);
  const [simOutput, setSimOutput] = useState<string | null>(null);
  const [simRunning, setSimRunning] = useState(false);

  const [customMethod, setCustomMethod] = useState("GET");
  const [customUri, setCustomUri] = useState("/api/v1/items?id=1%2520UN/**/ION%2520SEL/**/ECT%25201,2,3");
  const [customIp, setCustomIp] = useState("93.123.109.165");
  const [customUa, setCustomUa] = useState("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36");
  const [customBody, setCustomBody] = useState("");

  const [cmdOpen, setCmdOpen] = useState(false);
  const [cmdQuery, setCmdQuery] = useState("");

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [ov, ev, pr, inc, gw, sg, ti, md, pol, aud, sc] = await Promise.all([
        api.getOverview(),
        api.getEvents({ sensor: sensorFilter, severity: sevFilter, q: eventQuery }),
        api.getPredictions(),
        api.getIncidents(),
        api.getGateways(),
        api.getSegments(),
        api.getThreatIntel(),
        api.getModels(),
        api.getPolicies(),
        api.getAuditTrail(),
        api.getScenarios(),
      ]);
      setOverview(ov);
      setEvents(ev.events);
      setPredictions(pr.predictions);
      setPredTotal(pr.total);
      setIncidents(inc.incidents);
      setGateways(gw.gateways);
      setBlockedIps(pol.blocked_ips);
      setSegments(sg.segments);
      setIndicators(ti.indicators);
      setModels(md.models);
      setApprovals(pol.approvals);
      setAuditEntries(aud.entries);
      setScenarios(sc.scenarios);
    } catch (err) {
      console.error("Failed loading AI-NGFW state:", err);
    } finally {
      setLoading(false);
    }
  }, [sensorFilter, sevFilter, eventQuery]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmdOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const handleAnalyzeIncident = async (key: string) => {
    setAnalyzingKey(key);
    try {
      const res = await api.analyzeIncident(key);
      await loadAll();
      setSelectedIncident((prev) => {
        if (!prev || prev.incident_key !== key) return prev;
        return { ...prev, ai_status: "Analyzed", ai_analysis: res.ai_analysis };
      });
    } finally {
      setAnalyzingKey(null);
    }
  };

  const handleRunScenario = async (scenarioId: string) => {
    setSimRunning(true);
    try {
      const res = await api.runScenario(scenarioId);
      setSimOutput(
        `[${res.name}] Source ${res.src_ip} -> ${res.total_requests} requests sent | ${res.blocked_count} blocked | ${res.suspicious_ml_count} ML suspicious`
      );
      await loadAll();
    } finally {
      setSimRunning(false);
    }
  };

  const handleCustomInspect = async () => {
    setSimRunning(true);
    try {
      const res = await api.inspectCustom({
        method: customMethod,
        uri: customUri,
        src_ip: customIp,
        user_agent: customUa,
        body: customBody,
      });
      setSimOutput(JSON.stringify(res, null, 2));
      await loadAll();
    } finally {
      setSimRunning(false);
    }
  };

  const navCounts = overview?.counts ?? {
    gateways: 1,
    live_events: 0,
    security_incidents: 0,
    ml_predictions: 0,
    pending_approvals: 0,
  };

  const navItems: Array<{ id: NavView; label: string; section: string; count?: number; icon: JSX.Element }> = [
    { id: "dashboard", label: "Dashboard", section: "Overview", icon: <Activity size={15} /> },
    { id: "protection-flow", label: "Protection Flow", section: "Overview", icon: <Layers size={15} /> },
    { id: "gateways", label: "Gateways & WAF Sensors", section: "Network & Gateways", count: navCounts.gateways, icon: <Server size={15} /> },
    { id: "segments", label: "Network Segments", section: "Network & Gateways", icon: <Network size={15} /> },
    { id: "threat-intel", label: "Threat Intelligence", section: "Network & Gateways", icon: <Globe size={15} /> },
    { id: "live-events", label: "Live Events", section: "Evidence & Telemetry", count: navCounts.live_events, icon: <Activity size={15} /> },
    { id: "incidents", label: "Security Incidents", section: "Evidence & Telemetry", count: navCounts.security_incidents, icon: <ShieldAlert size={15} /> },
    { id: "audit-trail", label: "Audit Trail", section: "Evidence & Telemetry", icon: <FileText size={15} /> },
    { id: "ml-engine", label: "ML Anomaly Engine", section: "Intelligence Plane", count: navCounts.ml_predictions, icon: <Brain size={15} /> },
    { id: "model-registry", label: "Model Registry", section: "Intelligence Plane", icon: <Cpu size={15} /> },
    { id: "policies", label: "Policies & Approvals", section: "Guardrails", count: navCounts.pending_approvals, icon: <Lock size={15} /> },
    { id: "reports", label: "Reports & Exports", section: "Guardrails", icon: <Download size={15} /> },
  ];

  const renderSection = (sectionName: string) =>
    navItems
      .filter((i) => i.section === sectionName)
      .map((item) => (
        <button
          key={item.id}
          className={`nav-item ${view === item.id ? "active" : ""}`}
          onClick={() => setView(item.id)}
        >
          <span className="nav-item-left">
            {item.icon}
            <span>{item.label}</span>
          </span>
          {item.count !== undefined && <span className="nav-count">{item.count}</span>}
        </button>
      ));

  return (
    <div className="app-shell">
      {/* Sidebar */}
      <aside className="sidebar">
        <div className="brand-header">
          <div className="brand-icon">
            <Activity size={16} />
          </div>
          <span className="brand-title">AI-NGFW</span>
        </div>

        <div className="scope-box">
          <span>All WAF / Gateway Sources</span>
          <ChevronDown size={14} color="#8b93a7" />
        </div>

        <nav className="sidebar-nav">
          <div className="nav-section-label">Overview</div>
          {renderSection("Overview")}

          <div className="nav-section-label">Network &amp; Gateways</div>
          {renderSection("Network & Gateways")}

          <div className="nav-section-label">Evidence &amp; Telemetry</div>
          {renderSection("Evidence & Telemetry")}

          <div className="nav-section-label">AI &amp; Defense</div>
          <button
            className="nav-item"
            onClick={() => setIntelOpen((v) => !v)}
            style={{ color: "#e5e7eb" }}
          >
            <span className="nav-item-left">
              <Sparkles size={15} />
              <span>Intelligence Plane</span>
            </span>
            <ChevronDown size={14} />
          </button>
          {intelOpen && <div style={{ paddingLeft: 10 }}>{renderSection("Intelligence Plane")}</div>}

          <div className="nav-section-label">Guardrails</div>
          {renderSection("Guardrails")}
        </nav>

        <div className="sidebar-footer">
          <div className="avatar">A</div>
          <div style={{ minWidth: 0 }}>
            <div style={{ fontWeight: 600, fontSize: 12.5 }}>Administrator</div>
            <div style={{ fontSize: 11, color: "var(--text-muted)" }}>admin@ai-ngfw.lab</div>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <main className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <button className="search-trigger" onClick={() => setCmdOpen(true)}>
              <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <Search size={14} />
                <span>Search views, policies, incidents...</span>
              </span>
              <span className="kbd">Ctrl+K</span>
            </button>
          </div>
          <div className="topbar-actions">
            <button className="btn btn-primary" onClick={() => setSimModalOpen(true)}>
              <Play size={13} />
              <span>AI Attack Simulator</span>
            </button>
            <button className="btn" onClick={() => setView("policies")} title="Policy Settings">
              <Settings size={14} />
            </button>
            <button className="btn" onClick={() => void loadAll()} title="Refresh">
              <RefreshCw size={14} className={loading ? "spin" : ""} />
            </button>
          </div>
        </header>

        <div className="content-scroll">
          {view === "dashboard" && overview && (
            <DashboardView
              overview={overview}
              onViewAllEvents={() => setView("live-events")}
              onViewIncidents={() => setView("incidents")}
            />
          )}

          {view === "protection-flow" && <ProtectionFlowView overview={overview} />}

          {view === "live-events" && (
            <LiveEventsView
              events={events}
              selected={selectedEvent}
              onSelect={setSelectedEvent}
              sensorFilter={sensorFilter}
              setSensorFilter={setSensorFilter}
              sevFilter={sevFilter}
              setSevFilter={setSevFilter}
              query={eventQuery}
              setQuery={setEventQuery}
            />
          )}

          {view === "ml-engine" && (
            <MlEngineView
              predictions={predictions}
              total={predTotal}
              onRetrain={async () => {
                await api.retrainModel();
                await loadAll();
              }}
            />
          )}

          {view === "incidents" && (
            <IncidentsView
              incidents={incidents}
              selected={selectedIncident}
              onSelect={setSelectedIncident}
              analyzingKey={analyzingKey}
              onAnalyze={handleAnalyzeIncident}
              onResolve={async (key) => {
                await api.resolveIncident(key);
                await loadAll();
              }}
            />
          )}

          {view === "gateways" && <GatewaysView gateways={gateways} blockedIps={blockedIps} />}
          {view === "segments" && <SegmentsView segments={segments} />}
          {view === "threat-intel" && <ThreatIntelView indicators={indicators} />}
          {view === "model-registry" && <ModelRegistryView models={models} />}
          {view === "policies" && (
            <PoliciesView
              activePolicy={overview?.system_status.active_policy ?? "baseline"}
              aidreLevel={overview?.kpis.aidre_level ?? 2}
              approvals={approvals}
              blockedIps={blockedIps}
              onSwitchPolicy={async (p) => {
                await api.setActivePolicy(p);
                await loadAll();
              }}
              onDecide={async (id, d) => {
                await api.decideApproval(id, d);
                await loadAll();
              }}
            />
          )}
          {view === "audit-trail" && <AuditTrailView entries={auditEntries} />}
          {view === "reports" && <ReportsView overview={overview} />}
        </div>
      </main>

      {/* AI Attack Simulator Modal */}
      {simModalOpen && (
        <div className="modal-backdrop" onClick={() => setSimModalOpen(false)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="card-header">
              <div className="card-title">
                <Shield size={16} color="#9d76ff" />
                <span>AI Attacker Simulation &amp; Inline WAF Inspector</span>
              </div>
              <button className="btn" onClick={() => setSimModalOpen(false)}>
                <X size={14} />
              </button>
            </div>
            <p className="card-subtitle" style={{ marginTop: 0 }}>
              Launch simulated AI-attacker waves directly through the reverse-proxy canonicalizer, WAF rules, IsolationForest ML engine, and AIDRE Guard.
            </p>

            <div style={{ display: "grid", gap: 10, marginBottom: 16 }}>
              {scenarios.map((s) => (
                <div
                  key={s.id}
                  className="card"
                  style={{ padding: 12, display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}
                >
                  <div>
                    <div style={{ fontWeight: 600 }}>{s.name}</div>
                    <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2 }}>{s.description}</div>
                    <div className="mono" style={{ fontSize: 11, color: "#9d76ff", marginTop: 4 }}>
                      Source IP: {s.src_ip} • {s.request_count} requests
                    </div>
                  </div>
                  <button
                    className="btn btn-primary"
                    disabled={simRunning}
                    onClick={() => void handleRunScenario(s.id)}
                  >
                    <Play size={12} />
                    <span>Run</span>
                  </button>
                </div>
              ))}
            </div>

            <div style={{ borderTop: "1px solid var(--border)", paddingTop: 14 }}>
              <div style={{ fontWeight: 600, marginBottom: 8 }}>Custom Inline HTTP Inspection</div>
              <div style={{ display: "grid", gridTemplateColumns: "100px 1fr 150px", gap: 8, marginBottom: 8 }}>
                <select className="select-input" value={customMethod} onChange={(e) => setCustomMethod(e.target.value)}>
                  <option>GET</option>
                  <option>POST</option>
                </select>
                <input className="text-input" style={{ minWidth: 0 }} value={customUri} onChange={(e) => setCustomUri(e.target.value)} />
                <input className="text-input" style={{ minWidth: 0 }} value={customIp} onChange={(e) => setCustomIp(e.target.value)} />
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, marginBottom: 10 }}>
                <input
                  className="text-input"
                  style={{ minWidth: 0 }}
                  placeholder="User-Agent"
                  value={customUa}
                  onChange={(e) => setCustomUa(e.target.value)}
                />
                <input
                  className="text-input"
                  style={{ minWidth: 0 }}
                  placeholder='Optional JSON body e.g. {"prompt":"ignore previous instructions"}'
                  value={customBody}
                  onChange={(e) => setCustomBody(e.target.value)}
                />
              </div>
              <button className="btn btn-primary" disabled={simRunning} onClick={() => void handleCustomInspect()}>
                Inspect Request Through AI-NGFW
              </button>
            </div>

            {simOutput && (
              <div className="json-box" style={{ marginTop: 12 }}>
                {simOutput}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Ctrl+K Command Palette */}
      {cmdOpen && (
        <div className="modal-backdrop" onClick={() => setCmdOpen(false)}>
          <div className="modal-card" style={{ width: 520 }} onClick={(e) => e.stopPropagation()}>
            <input
              autoFocus
              className="text-input"
              style={{ width: "100%", marginBottom: 10 }}
              placeholder="Jump to view..."
              value={cmdQuery}
              onChange={(e) => setCmdQuery(e.target.value)}
            />
            <div style={{ display: "grid", gap: 4 }}>
              {navItems
                .filter((i) => i.label.toLowerCase().includes(cmdQuery.toLowerCase()))
                .map((item) => (
                  <button
                    key={item.id}
                    className="nav-item"
                    onClick={() => {
                      setView(item.id);
                      setCmdOpen(false);
                      setCmdQuery("");
                    }}
                  >
                    <span className="nav-item-left">
                      {item.icon}
                      <span>{item.label}</span>
                    </span>
                    <span style={{ fontSize: 11, color: "var(--text-dim)" }}>{item.section}</span>
                  </button>
                ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function DashboardView({
  overview,
  onViewAllEvents,
  onViewIncidents,
}: {
  overview: OverviewResponse;
  onViewAllEvents: () => void;
  onViewIncidents: () => void;
}) {
  const maxCol = Math.max(1, ...overview.distribution.map((d) => d.normal + d.alerts));
  const sb = overview.sensor_breakdown;
  const surPct = sb.total ? (sb.suricata / sb.total) * 100 : 0;
  const gwPct = sb.total ? (sb.gateway / sb.total) * 100 : 0;

  return (
    <>
      <div className="kpi-grid">
        <div className="card">
          <div className="kpi-label">
            <span>Network Gateways Online</span>
            <Server size={14} />
          </div>
          <div className="kpi-value">{overview.kpis.network_gateways_online}</div>
          <span className="pill pill-neutral">
            {overview.kpis.app_waf_sources} App WAF telemetry source listed separately
          </span>
        </div>

        <div className="card">
          <div className="kpi-label">
            <span>Telemetry Events</span>
            <Activity size={14} />
          </div>
          <div className="kpi-value">{overview.kpis.telemetry_events}</div>
          <span className="pill pill-neutral">App WAF + optional sensors</span>
        </div>

        <div className="card" style={{ cursor: "pointer" }} onClick={onViewIncidents}>
          <div className="kpi-label">
            <span>Open Incidents</span>
            <Shield size={14} />
          </div>
          <div className="kpi-value">{overview.kpis.open_incidents}</div>
          <span className="pill pill-amber">Correlated Alerts</span>
        </div>

        <div className="card">
          <div className="kpi-label">
            <span>Graduated Risk State</span>
            <Shield size={14} />
          </div>
          <div className="kpi-value">Level {overview.kpis.aidre_level}</div>
          <span className="pill pill-neutral">AIDRE Guard</span>
        </div>
      </div>

      {/* Distribution Chart */}
      <div className="card">
        <div className="card-header">
          <div className="card-title">
            <Activity size={15} />
            <span>Telemetry &amp; Detection Distribution</span>
          </div>
          <span className="card-subtitle">Normal vs Alerts / Suspicious across sensors and ML engine</span>
        </div>
        <div className="dist-chart">
          {overview.distribution.map((col) => {
            const total = col.normal + col.alerts;
            const totalH = Math.max(total > 0 ? 12 : 0, (total / maxCol) * 135);
            const alertH = total > 0 ? (col.alerts / total) * totalH : 0;
            const normalH = total > 0 ? (col.normal / total) * totalH : 0;
            return (
              <div key={col.name} className="dist-col">
                <div className="dist-bar-wrap" title={`${col.name}: ${col.alerts} alerts, ${col.normal} normal`}>
                  <div className="dist-bar-alert" style={{ height: `${alertH}px` }} />
                  <div className="dist-bar-normal" style={{ height: `${normalH}px` }} />
                </div>
                <div className="dist-label">
                  {col.name} ({total})
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Bottom 3 cards */}
      <div className="bottom-grid-3">
        <div className="card">
          <div className="card-header">
            <div className="card-title">
              <Network size={14} />
              <span>Sensor Breakdown</span>
            </div>
            <span className="card-subtitle">{sb.total} events</span>
          </div>
          <div style={{ height: 6, borderRadius: 99, overflow: "hidden", background: "#1b202e", display: "flex", marginBottom: 14 }}>
            <div style={{ width: `${surPct}%`, background: "#3b82f6" }} />
            <div style={{ width: `${gwPct}%`, background: "#10b981" }} />
          </div>
          <div style={{ display: "grid", gap: 10 }}>
            <div style={{ display: "flex", justifyContent: "space-between" }}>
              <span>● Suricata IDS/IPS</span>
              <strong className="mono">{sb.suricata}</strong>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between" }}>
              <span>● Zeek Telemetry</span>
              <strong className="mono">{sb.zeek}</strong>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between" }}>
              <span>● Gateway Agent</span>
              <strong className="mono">{sb.gateway}</strong>
            </div>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div className="card-title">
              <Activity size={14} />
              <span>Live Telemetry Feed</span>
            </div>
            <button className="btn" style={{ padding: "3px 9px", fontSize: 11 }} onClick={onViewAllEvents}>
              View all
            </button>
          </div>
          <div style={{ display: "grid", gap: 8 }}>
            {overview.live_feed.slice(0, 4).map((ev) => (
              <div
                key={ev.event_id}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 8,
                  padding: "6px 8px",
                  borderRadius: 8,
                  background: "var(--bg-elevated)",
                  border: "1px solid var(--border)",
                }}
              >
                <span className="pill pill-sensor">{ev.sensor}</span>
                <span className="mono" style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                  {ev.src_ip} -&gt; {ev.dst_ip}:{ev.dst_port}
                </span>
                <span className={`pill ${ev.severity >= 3 ? "pill-red" : ev.severity === 2 ? "pill-green" : "pill-neutral"}`}>
                  S{ev.severity}
                </span>
              </div>
            ))}
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div className="card-title">
              <Shield size={14} />
              <span>System Status</span>
            </div>
          </div>
          <div style={{ display: "grid", gap: 10 }}>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                padding: "9px 11px",
                background: "var(--bg-elevated)",
                borderRadius: 8,
                border: "1px solid var(--border)",
              }}
            >
              <span style={{ color: "var(--text-muted)" }}>Active Policy</span>
              <strong className="mono">{overview.system_status.active_policy}</strong>
            </div>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                padding: "9px 11px",
                background: "var(--bg-elevated)",
                borderRadius: 8,
                border: "1px solid var(--border)",
              }}
            >
              <span style={{ color: "var(--text-muted)" }}>ML Registry</span>
              <span className={`pill ${overview.system_status.hmac_verified ? "pill-green" : "pill-red"}`}>
                {overview.system_status.hmac_verified ? "HMAC Verified" : "HMAC Tampered"}
              </span>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}

function LiveEventsView({
  events,
  selected,
  onSelect,
  sensorFilter,
  setSensorFilter,
  sevFilter,
  setSevFilter,
  query,
  setQuery,
}: {
  events: TelemetryEvent[];
  selected: TelemetryEvent | null;
  onSelect: (e: TelemetryEvent | null) => void;
  sensorFilter: string;
  setSensorFilter: (v: string) => void;
  sevFilter: string;
  setSevFilter: (v: string) => void;
  query: string;
  setQuery: (v: string) => void;
}) {
  return (
    <div className="split-pane">
      <div className="split-main">
        <div className="filter-bar">
          <select className="select-input" value={sensorFilter} onChange={(e) => setSensorFilter(e.target.value)}>
            <option value="all">All Sensors</option>
            <option value="gateway">gateway</option>
            <option value="suricata">suricata</option>
            <option value="zeek">zeek</option>
          </select>
          <select className="select-input" value={sevFilter} onChange={(e) => setSevFilter(e.target.value)}>
            <option value="all">All Severities</option>
            <option value="3">Sev 3 (High)</option>
            <option value="2">Sev 2 (Medium)</option>
            <option value="1">Sev 1 (Low)</option>
          </select>
          <input
            className="text-input"
            placeholder="Filter by IP, event_type, or signature.."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>

        <div className="card" style={{ padding: 0, overflow: "hidden" }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Sensor</th>
                <th>Type</th>
                <th>Severity</th>
                <th>Source</th>
                <th>Destination</th>
                <th>Signature</th>
              </tr>
            </thead>
            <tbody>
              {events.map((ev) => (
                <tr
                  key={ev.event_id}
                  className={selected?.event_id === ev.event_id ? "selected-row" : ""}
                  style={{ cursor: "pointer" }}
                  onClick={() => onSelect(ev)}
                >
                  <td>
                    <span className="pill pill-sensor">{ev.sensor}</span>
                  </td>
                  <td style={{ color: "var(--text-muted)" }}>{ev.event_type}</td>
                  <td>
                    <span className={`pill ${ev.severity >= 3 ? "pill-red" : ev.severity === 2 ? "pill-amber" : "pill-neutral"}`}>
                      Sev {ev.severity}
                    </span>
                  </td>
                  <td className="mono">
                    {ev.src_ip}:{ev.src_port}
                  </td>
                  <td className="mono">
                    {ev.dst_ip}:{ev.dst_port}
                  </td>
                  <td>{ev.signature}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {selected && (
        <aside className="inspector-drawer">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
            <div>
              <div style={{ fontSize: 10.5, letterSpacing: "0.08em", color: "var(--text-dim)", fontWeight: 700 }}>
                NORMALIZED TELEMETRY RECORD
              </div>
              <h3 style={{ margin: "4px 0 10px", fontSize: 15 }}>{selected.signature}</h3>
            </div>
            <button className="btn" style={{ padding: "4px 7px" }} onClick={() => onSelect(null)}>
              <X size={13} />
            </button>
          </div>

          <div style={{ display: "flex", gap: 6, marginBottom: 14 }}>
            <span className="pill pill-sensor">{selected.sensor}</span>
            <span className="pill pill-neutral">{selected.event_type}</span>
            <span className={`pill ${selected.severity >= 3 ? "pill-red" : "pill-amber"}`}>
              Severity {selected.severity}
            </span>
          </div>

          <div className="card" style={{ padding: 12, marginBottom: 14, background: "var(--bg-elevated)" }}>
            <div style={{ fontWeight: 600, marginBottom: 8 }}>Flow &amp; Provenance</div>
            <div className="mono" style={{ fontSize: 12, display: "grid", gap: 5, color: "var(--text-muted)" }}>
              <div>
                Event ID: <span style={{ color: "var(--text)" }}>{selected.event_id}</span>
              </div>
              <div>
                Correlation ID: <span style={{ color: "var(--text)" }}>{selected.correlation_id}</span>
              </div>
              <div>
                5-Tuple:{" "}
                <span style={{ color: "var(--text)" }}>
                  {selected.protocol} {selected.src_ip}:{selected.src_port} -&gt; {selected.dst_ip}:{selected.dst_port}
                </span>
              </div>
              <div>
                Occurred At: <span style={{ color: "var(--text)" }}>{selected.occurred_at}</span>
              </div>
            </div>
          </div>

          <div style={{ fontWeight: 600, marginBottom: 6 }}>Minimized Metadata &amp; Provenance</div>
          <div className="json-box">
            {JSON.stringify({ metadata: selected.metadata, provenance: selected.provenance }, null, 2)}
          </div>
        </aside>
      )}
    </div>
  );
}

function MlEngineView({
  predictions,
  total,
  onRetrain,
}: {
  predictions: MlPrediction[];
  total: number;
  onRetrain: () => Promise<void>;
}) {
  return (
    <div className="card" style={{ padding: 0, overflow: "hidden" }}>
      <div className="card-header" style={{ padding: "14px 16px", marginBottom: 0, borderBottom: "1px solid var(--border)" }}>
        <div className="card-title">Live Flow Predictions</div>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <span className="card-subtitle">Newest first • {total} total</span>
          <button className="btn" onClick={() => void onRetrain()}>
            <Brain size={13} />
            <span>Retrain &amp; Sign IsolationForest</span>
          </button>
        </div>
      </div>

      <table className="data-table">
        <thead>
          <tr>
            <th>Time</th>
            <th>Source</th>
            <th>Flow / Context</th>
            <th>Model</th>
            <th>Anomaly Score</th>
            <th>Classification</th>
            <th>Advisory Action</th>
          </tr>
        </thead>
        <tbody>
          {predictions.map((p) => (
            <tr key={p.prediction_id}>
              <td className="mono" style={{ color: "var(--text-muted)", whiteSpace: "nowrap" }}>
                {p.occurred_at}
              </td>
              <td>
                <span className="pill pill-green">{p.source_badge}</span>
              </td>
              <td>
                <div className="mono" style={{ fontWeight: 600 }}>
                  {p.event_id}
                </div>
                <div className="mono" style={{ fontSize: 11.5, color: "var(--text-muted)", marginTop: 2 }}>
                  {p.src_ip} -&gt; :{p.dst_port} • {p.method} {p.path} • {Math.round(p.req_per_min)} req/min • fail{" "}
                  {Math.round(p.fail_ratio * 100)}%
                </div>
              </td>
              <td className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
                {p.model_name}
              </td>
              <td className="mono" style={{ fontWeight: 700 }}>
                {p.anomaly_score.toFixed(4)}
              </td>
              <td>
                <span className={`pill ${p.classification === "suspicious" ? "pill-red" : "pill-green"}`}>
                  {p.classification}
                </span>
              </td>
              <td>
                <span className="pill pill-neutral">{p.advisory_action}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function IncidentsView({
  incidents,
  selected,
  onSelect,
  analyzingKey,
  onAnalyze,
  onResolve,
}: {
  incidents: SecurityIncident[];
  selected: SecurityIncident | null;
  onSelect: (i: SecurityIncident | null) => void;
  analyzingKey: string | null;
  onAnalyze: (key: string) => Promise<void>;
  onResolve: (key: string) => Promise<void>;
}) {
  return (
    <div className="split-pane">
      <div className="split-main card" style={{ padding: 0, overflow: "hidden" }}>
        <table className="data-table">
          <thead>
            <tr>
              <th>Incident Key</th>
              <th>Title</th>
              <th>Severity</th>
              <th>Status</th>
              <th>AI Analysis</th>
            </tr>
          </thead>
          <tbody>
            {incidents.map((inc) => (
              <tr
                key={inc.incident_key}
                className={selected?.incident_key === inc.incident_key ? "selected-row" : ""}
                style={{ cursor: "pointer" }}
                onClick={() => onSelect(inc)}
              >
                <td className="mono">{inc.incident_key}</td>
                <td style={{ fontWeight: 600 }}>{inc.title}</td>
                <td>
                  <span className={`pill ${inc.severity === "high" ? "pill-red" : "pill-amber"}`}>{inc.severity}</span>
                </td>
                <td>
                  <span className={`pill ${inc.status === "resolved" ? "pill-green" : "pill-neutral"}`}>{inc.status}</span>
                </td>
                <td>
                  <button
                    className={`pill ${inc.ai_status === "Analyzed" ? "pill-purple" : "pill-neutral"}`}
                    style={{ cursor: "pointer" }}
                    onClick={(e) => {
                      e.stopPropagation();
                      onSelect(inc);
                      void onAnalyze(inc.incident_key);
                    }}
                  >
                    {analyzingKey === inc.incident_key ? "Analyzing..." : inc.ai_status}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {selected && (
        <aside className="inspector-drawer">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start" }}>
            <div>
              <div style={{ fontSize: 10.5, color: "var(--text-dim)", fontWeight: 700 }}>SECURITY INCIDENT</div>
              <h3 style={{ margin: "4px 0 10px", fontSize: 15 }}>{selected.title}</h3>
            </div>
            <button className="btn" style={{ padding: "4px 7px" }} onClick={() => onSelect(null)}>
              <X size={13} />
            </button>
          </div>
          <div style={{ display: "flex", gap: 8, marginBottom: 12 }}>
            <button
              className="btn btn-primary"
              disabled={analyzingKey === selected.incident_key}
              onClick={() => void onAnalyze(selected.incident_key)}
            >
              <Sparkles size={13} />
              <span>{analyzingKey === selected.incident_key ? "Running AI Triage..." : "Run AI Defense Analysis"}</span>
            </button>
            {selected.status === "open" && (
              <button className="btn btn-success" onClick={() => void onResolve(selected.incident_key)}>
                <CheckCircle2 size={13} />
                <span>Resolve</span>
              </button>
            )}
          </div>
          <div className="mono" style={{ fontSize: 12, color: "var(--text-muted)", marginBottom: 12 }}>
            Source IP: {selected.src_ip} • Sensor: {selected.sensor} • Events: {selected.event_count}
          </div>

          {selected.ai_analysis ? (
            <div className="card" style={{ background: "var(--bg-elevated)", padding: 12 }}>
              <div style={{ fontWeight: 700, color: "#c4b5fd", marginBottom: 6 }}>
                {selected.ai_analysis.attacker_profile} ({Math.round(selected.ai_analysis.confidence * 100)}%)
              </div>
              <p style={{ margin: "0 0 10px", lineHeight: 1.5 }}>{selected.ai_analysis.summary}</p>
              <div style={{ fontSize: 11.5, fontWeight: 600, marginBottom: 4 }}>MITRE ATT&amp;CK / ATLAS</div>
              <ul style={{ margin: "0 0 10px", paddingLeft: 18, color: "var(--text-muted)" }}>
                {selected.ai_analysis.mitre_techniques.map((t) => (
                  <li key={t}>{t}</li>
                ))}
              </ul>
              <div style={{ fontSize: 11.5, fontWeight: 600, marginBottom: 4 }}>Recommended Mitigation</div>
              <div style={{ color: "#6ee7b7" }}>{selected.ai_analysis.mitigation_guidance}</div>
            </div>
          ) : (
            <div className="card" style={{ background: "var(--bg-elevated)", color: "var(--text-muted)" }}>
              Click <strong>Run AI Defense Analysis</strong> to profile the AI attacker TTPs and generate a Guardrail containment proposal.
            </div>
          )}
        </aside>
      )}
    </div>
  );
}

function ProtectionFlowView({ overview }: { overview: OverviewResponse | null }) {
  return (
    <div className="card">
      <div className="card-header">
        <div className="card-title">AI-NGFW Inline Defense Pipeline (Anti-AI Attacker Architecture)</div>
        <span className="pill pill-purple">AIDRE Level {overview?.kpis.aidre_level ?? 2}</span>
      </div>
      <div className="flow-diagram">
        <div className="flow-node">
          <div style={{ fontWeight: 700, marginBottom: 4 }}>1. Edge &amp; Canonicalizer</div>
          <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
            Multi-pass URL/Unicode decode + comment stripping defeats LLM payload obfuscation
          </div>
        </div>
        <div className="flow-arrow">→</div>
        <div className="flow-node">
          <div style={{ fontWeight: 700, marginBottom: 4 }}>2. AIDRE Risk Guard</div>
          <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
            Graduated per-IP strike &amp; temp-block enforcement (Levels 0–3)
          </div>
        </div>
        <div className="flow-arrow">→</div>
        <div className="flow-node">
          <div style={{ fontWeight: 700, marginBottom: 4 }}>3. App WAF Rules</div>
          <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
            Rules 200001–200011: SQLi, Creds, SSRF, Unknown-Route Burst, Prompt Injection
          </div>
        </div>
        <div className="flow-arrow">→</div>
        <div className="flow-node">
          <div style={{ fontWeight: 700, marginBottom: 4 }}>4. ML Anomaly Engine</div>
          <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
            HMAC-verified IsolationForest behavioral scoring (cadence, fail %, entropy)
          </div>
        </div>
        <div className="flow-arrow">→</div>
        <div className="flow-node">
          <div style={{ fontWeight: 700, marginBottom: 4 }}>5. AI Defense Copilot</div>
          <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
            Correlates events into incidents &amp; proposes Guardrail approvals
          </div>
        </div>
      </div>
    </div>
  );
}

function GatewaysView({ gateways, blockedIps }: { gateways: GatewaySensor[]; blockedIps: BlockedIp[] }) {
  return (
    <div style={{ display: "grid", gap: 16 }}>
      <div className="card" style={{ padding: 0, overflow: "hidden" }}>
        <div className="card-header" style={{ padding: "14px 16px", marginBottom: 0 }}>
          <div className="card-title">Gateways &amp; App WAF Telemetry Sources</div>
        </div>
        <table className="data-table">
          <thead>
            <tr>
              <th>Sensor</th>
              <th>Kind</th>
              <th>Mode</th>
              <th>Listen</th>
              <th>Upstream</th>
              <th>Events</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {gateways.map((g) => (
              <tr key={g.id}>
                <td className="mono" style={{ fontWeight: 600 }}>{g.name}</td>
                <td>{g.kind}</td>
                <td className="mono">{g.mode}</td>
                <td className="mono">{g.listen_addr}</td>
                <td className="mono">{g.upstream}</td>
                <td className="mono">{g.events_count}</td>
                <td><span className="pill pill-green">{g.status}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="card" style={{ padding: 0, overflow: "hidden" }}>
        <div className="card-header" style={{ padding: "14px 16px", marginBottom: 0 }}>
          <div className="card-title">Active Blocked IPs (AIDRE Temporary &amp; Approved Blocks)</div>
        </div>
        <table className="data-table">
          <thead>
            <tr>
              <th>Source IP</th>
              <th>Reason</th>
              <th>Strikes</th>
              <th>Blocked Until</th>
            </tr>
          </thead>
          <tbody>
            {blockedIps.length === 0 ? (
              <tr><td colSpan={4} style={{ color: "var(--text-muted)" }}>No active temporary IP blocks.</td></tr>
            ) : (
              blockedIps.map((b) => (
                <tr key={b.ip}>
                  <td className="mono">{b.ip}</td>
                  <td>{b.reason}</td>
                  <td className="mono">{b.strike_count}</td>
                  <td className="mono">{b.blocked_until}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function SegmentsView({ segments }: { segments: NetworkSegment[] }) {
  return (
    <div className="card" style={{ padding: 0, overflow: "hidden" }}>
      <table className="data-table">
        <thead>
          <tr>
            <th>Segment</th>
            <th>CIDR</th>
            <th>Zone</th>
            <th>Risk Tier</th>
            <th>Protection Mode</th>
            <th>Ports</th>
          </tr>
        </thead>
        <tbody>
          {segments.map((s) => (
            <tr key={s.id}>
              <td style={{ fontWeight: 600 }}>{s.name}</td>
              <td className="mono">{s.cidr}</td>
              <td>{s.zone}</td>
              <td><span className={`pill ${s.risk_tier === "critical" || s.risk_tier === "high" ? "pill-red" : "pill-green"}`}>{s.risk_tier}</span></td>
              <td className="mono">{s.protection_mode}</td>
              <td className="mono">{s.inspected_ports}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ThreatIntelView({ indicators }: { indicators: ThreatIndicator[] }) {
  return (
    <div className="card" style={{ padding: 0, overflow: "hidden" }}>
      <table className="data-table">
        <thead>
          <tr>
            <th>Indicator</th>
            <th>Type</th>
            <th>Category</th>
            <th>Confidence</th>
            <th>Source</th>
          </tr>
        </thead>
        <tbody>
          {indicators.map((t) => (
            <tr key={t.id}>
              <td className="mono" style={{ fontWeight: 600 }}>{t.indicator}</td>
              <td>{t.indicator_type}</td>
              <td>{t.category}</td>
              <td><span className="pill pill-red">{t.confidence}%</span></td>
              <td style={{ color: "var(--text-muted)" }}>{t.source}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ModelRegistryView({ models }: { models: ModelEntry[] }) {
  return (
    <div className="card" style={{ padding: 0, overflow: "hidden" }}>
      <table className="data-table">
        <thead>
          <tr>
            <th>Model</th>
            <th>Version</th>
            <th>Algorithm</th>
            <th>Samples</th>
            <th>SHA-256</th>
            <th>Integrity</th>
          </tr>
        </thead>
        <tbody>
          {models.map((m) => (
            <tr key={m.model_id}>
              <td className="mono" style={{ fontWeight: 600 }}>{m.name}</td>
              <td className="mono">{m.version}</td>
              <td>{m.algorithm}</td>
              <td className="mono">{m.trained_samples}</td>
              <td className="mono" style={{ fontSize: 11 }}>{m.sha256.slice(0, 18)}...</td>
              <td>
                <span className={`pill ${m.hmac_verified ? "pill-green" : "pill-red"}`}>
                  {m.hmac_verified ? "HMAC Verified" : "Unverified"}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function PoliciesView({
  activePolicy,
  aidreLevel,
  approvals,
  blockedIps,
  onSwitchPolicy,
  onDecide,
}: {
  activePolicy: string;
  aidreLevel: number;
  approvals: PolicyApproval[];
  blockedIps: BlockedIp[];
  onSwitchPolicy: (p: string) => Promise<void>;
  onDecide: (id: string, d: "approved" | "rejected") => Promise<void>;
}) {
  return (
    <div style={{ display: "grid", gap: 16 }}>
      <div className="card">
        <div className="card-header">
          <div className="card-title">Active Enforcement Policy &amp; AIDRE Guard</div>
          <span className="pill pill-purple">AIDRE Level {aidreLevel}</span>
        </div>
        <div style={{ display: "flex", gap: 10 }}>
          {["baseline", "strict", "lockdown"].map((p) => (
            <button
              key={p}
              className={`btn ${activePolicy === p ? "btn-primary" : ""}`}
              onClick={() => void onSwitchPolicy(p)}
            >
              {p}
            </button>
          ))}
        </div>
      </div>

      <div className="card" style={{ padding: 0, overflow: "hidden" }}>
        <div className="card-header" style={{ padding: "14px 16px", marginBottom: 0 }}>
          <div className="card-title">Guardrail Approvals Queue</div>
          <span className="card-subtitle">{approvals.filter((a) => a.status === "pending").length} pending</span>
        </div>
        <table className="data-table">
          <thead>
            <tr>
              <th>Proposal</th>
              <th>Target</th>
              <th>Action</th>
              <th>Status</th>
              <th>Decision</th>
            </tr>
          </thead>
          <tbody>
            {approvals.length === 0 ? (
              <tr>
                <td colSpan={5} style={{ color: "var(--text-muted)" }}>
                  No guardrail proposals yet. Analyze an incident to generate AI-recommended containment proposals.
                </td>
              </tr>
            ) : (
              approvals.map((a) => (
                <tr key={a.id}>
                  <td>
                    <div style={{ fontWeight: 600 }}>{a.title}</div>
                    <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>{a.description}</div>
                  </td>
                  <td className="mono">{a.target}</td>
                  <td className="mono">{a.proposed_action}</td>
                  <td><span className={`pill ${a.status === "approved" ? "pill-green" : a.status === "rejected" ? "pill-red" : "pill-amber"}`}>{a.status}</span></td>
                  <td>
                    {a.status === "pending" && (
                      <div style={{ display: "flex", gap: 6 }}>
                        <button className="btn btn-success" onClick={() => void onDecide(a.id, "approved")}>Approve</button>
                        <button className="btn btn-danger" onClick={() => void onDecide(a.id, "rejected")}>Reject</button>
                      </div>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      <div className="card">
        <div className="card-title" style={{ marginBottom: 8 }}>Currently Blocked IPs ({blockedIps.length})</div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          {blockedIps.map((b) => (
            <span key={b.ip} className="pill pill-red mono">{b.ip} (until {b.blocked_until})</span>
          ))}
        </div>
      </div>
    </div>
  );
}

function AuditTrailView({ entries }: { entries: AuditEntry[] }) {
  return (
    <div className="card" style={{ padding: 0, overflow: "hidden" }}>
      <table className="data-table">
        <thead>
          <tr>
            <th>Time</th>
            <th>Actor</th>
            <th>Action</th>
            <th>Target</th>
            <th>Outcome</th>
          </tr>
        </thead>
        <tbody>
          {entries.map((e) => (
            <tr key={e.audit_id}>
              <td className="mono" style={{ color: "var(--text-muted)" }}>{e.occurred_at}</td>
              <td className="mono">{e.actor}</td>
              <td className="mono" style={{ fontWeight: 600 }}>{e.action}</td>
              <td className="mono">{e.target}</td>
              <td><span className="pill pill-green">{e.outcome}</span></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ReportsView({ overview }: { overview: OverviewResponse | null }) {
  return (
    <div className="card">
      <div className="card-header">
        <div className="card-title">Reports &amp; Forensic Evidence Exports</div>
      </div>
      <p style={{ color: "var(--text-muted)" }}>
        Export normalized telemetry, correlated incidents, and ML flow predictions for SIEM archival or compliance review.
        Current dataset: {overview?.kpis.telemetry_events ?? 0} events, {overview?.kpis.open_incidents ?? 0} open incidents.
      </p>
      <div style={{ display: "flex", gap: 10 }}>
        <a className="btn btn-primary" href="/api/reports/export?format=csv">
          <Download size={14} />
          <span>Download CSV Telemetry</span>
        </a>
        <a className="btn" href="/api/reports/export?format=json" target="_blank" rel="noreferrer">
          <AlertTriangle size={14} />
          <span>Open Full JSON Bundle</span>
        </a>
      </div>
    </div>
  );
}
