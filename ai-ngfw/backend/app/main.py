from __future__ import annotations

import csv
import io
import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel

from .ai_analyst import analyze_incident
from .db import get_conn, get_system_value, init_db, json_dumps, set_system_value
from .ml_engine import anomaly_engine
from .seed import seed_if_empty
from .simulator import SCENARIOS, run_simulation
from .waf_proxy import inspect_http_request, recompute_aidre_level


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    seed_if_empty()
    yield


app = FastAPI(
    title="AI-NGFW Control & Data Plane",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class PolicySwitchRequest(BaseModel):
    policy: str


class ApprovalDecisionRequest(BaseModel):
    decision: str  # approved | rejected


class SimulateRequest(BaseModel):
    scenario_id: str


class CustomInspectRequest(BaseModel):
    method: str = "GET"
    uri: str = "/.env"
    src_ip: str = "93.123.109.165"
    user_agent: str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    body: str = ""


class IngestEventRequest(BaseModel):
    sensor: str = "suricata"
    event_type: str = "alert"
    severity: int = 2
    src_ip: str
    dst_ip: str = "127.0.0.1"
    dst_port: int = 8080
    signature: str
    url: str = "/"
    method: str = "GET"


def _log_audit(conn: Any, actor: str, action: str, target: str, outcome: str, details: dict[str, Any]) -> None:
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    audit_id = f"aud_{int(datetime.now(timezone.utc).timestamp() * 1000)}"
    conn.execute(
        """
        INSERT INTO audit_trail (audit_id, actor, action, target, outcome, details_json, occurred_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (audit_id, actor, action, target, outcome, json_dumps(details), now_iso),
    )


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "service": "ai-ngfw"}


@app.get("/api/overview")
def get_overview() -> dict[str, Any]:
    with get_conn() as conn:
        total_events = conn.execute("SELECT COUNT(*) AS c FROM telemetry_events").fetchone()["c"]
        open_incidents = conn.execute(
            "SELECT COUNT(*) AS c FROM security_incidents WHERE status = 'open'"
        ).fetchone()["c"]
        ml_total = conn.execute("SELECT COUNT(*) AS c FROM ml_predictions").fetchone()["c"]
        pending_approvals = conn.execute(
            "SELECT COUNT(*) AS c FROM policies_approvals WHERE status = 'pending'"
        ).fetchone()["c"]

        # Network gateways vs App WAF sensors
        net_gateways_online = conn.execute(
            "SELECT COUNT(*) AS c FROM gateways_sensors WHERE kind != 'App WAF Sensor' AND status = 'online'"
        ).fetchone()["c"]
        app_waf_count = conn.execute(
            "SELECT COUNT(*) AS c FROM gateways_sensors WHERE kind = 'App WAF Sensor'"
        ).fetchone()["c"]

        active_policy = get_system_value(conn, "active_policy", "baseline")
        aidre_level = int(get_system_value(conn, "aidre_level", "2"))

        model_row = conn.execute(
            "SELECT * FROM model_registry WHERE active = 1 ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        hmac_verified = bool(model_row["hmac_verified"]) if model_row else False

        def sensor_counts(sensor_name: str) -> dict[str, int]:
            normal = conn.execute(
                "SELECT COUNT(*) AS c FROM telemetry_events WHERE sensor = ? AND event_type = 'allow'",
                (sensor_name,),
            ).fetchone()["c"]
            alerts = conn.execute(
                "SELECT COUNT(*) AS c FROM telemetry_events WHERE sensor = ? AND event_type = 'alert'",
                (sensor_name,),
            ).fetchone()["c"]
            return {"normal": normal, "alerts": alerts, "total": normal + alerts}

        suricata_stats = sensor_counts("suricata")
        zeek_stats = sensor_counts("zeek")
        gateway_stats = sensor_counts("gateway")
        ml_normal = conn.execute(
            "SELECT COUNT(*) AS c FROM ml_predictions WHERE classification = 'benign'"
        ).fetchone()["c"]
        ml_susp = conn.execute(
            "SELECT COUNT(*) AS c FROM ml_predictions WHERE classification = 'suspicious'"
        ).fetchone()["c"]

        recent_feed = [
            dict(r)
            for r in conn.execute(
                """
                SELECT event_id, sensor, event_type, severity, src_ip, dst_ip, dst_port, signature, occurred_at
                FROM telemetry_events
                ORDER BY id DESC
                LIMIT 6
                """
            ).fetchall()
        ]

    return {
        "kpis": {
            "network_gateways_online": net_gateways_online,
            "app_waf_sources": app_waf_count,
            "telemetry_events": total_events,
            "open_incidents": open_incidents,
            "aidre_level": aidre_level,
        },
        "distribution": [
            {"name": "Suricata", "normal": suricata_stats["normal"], "alerts": suricata_stats["alerts"]},
            {"name": "Zeek", "normal": zeek_stats["normal"], "alerts": zeek_stats["alerts"]},
            {"name": "Gateway", "normal": gateway_stats["normal"], "alerts": gateway_stats["alerts"]},
            {"name": "ML Engine", "normal": ml_normal, "alerts": ml_susp},
        ],
        "sensor_breakdown": {
            "total": total_events,
            "suricata": suricata_stats["total"],
            "zeek": zeek_stats["total"],
            "gateway": gateway_stats["total"],
        },
        "live_feed": recent_feed,
        "system_status": {
            "active_policy": active_policy,
            "hmac_verified": hmac_verified,
            "model_name": anomaly_engine.model_name,
        },
        "counts": {
            "gateways": app_waf_count + net_gateways_online,
            "live_events": total_events,
            "security_incidents": open_incidents,
            "ml_predictions": ml_total,
            "pending_approvals": pending_approvals,
        },
    }


@app.get("/api/events")
def list_events(
    sensor: str = Query("all"),
    severity: str = Query("all"),
    q: str = Query(""),
    limit: int = Query(150, le=500),
) -> dict[str, Any]:
    clauses = ["1=1"]
    params: list[Any] = []
    if sensor != "all":
        clauses.append("sensor = ?")
        params.append(sensor)
    if severity != "all":
        clauses.append("severity = ?")
        params.append(int(severity))
    if q.strip():
        like = f"%{q.strip()}%"
        clauses.append("(src_ip LIKE ? OR event_type LIKE ? OR signature LIKE ? OR event_id LIKE ?)")
        params.extend([like, like, like, like])

    sql = f"""
        SELECT * FROM telemetry_events
        WHERE {' AND '.join(clauses)}
        ORDER BY id DESC
        LIMIT ?
    """
    params.append(limit)

    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()

    items = []
    for r in rows:
        d = dict(r)
        d["metadata"] = json.loads(d.pop("metadata_json"))
        d["provenance"] = json.loads(d.pop("provenance_json"))
        items.append(d)
    return {"events": items, "total": len(items)}


@app.post("/api/telemetry/ingest")
def ingest_telemetry(req: IngestEventRequest) -> dict[str, Any]:
    return inspect_http_request(
        method=req.method,
        uri=req.url,
        src_ip=req.src_ip,
        user_agent="sensor-ingest/1.0",
        headers={},
        dst_ip=req.dst_ip,
        dst_port=req.dst_port,
        sensor_override=req.sensor,
    )


@app.get("/api/ml/predictions")
def list_ml_predictions(limit: int = Query(150, le=500)) -> dict[str, Any]:
    with get_conn() as conn:
        total = conn.execute("SELECT COUNT(*) AS c FROM ml_predictions").fetchone()["c"]
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM ml_predictions ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        ]
    return {"predictions": rows, "total": total}


@app.post("/api/ml/retrain")
def retrain_ml_model() -> dict[str, Any]:
    info = anomaly_engine.ensure_trained_model(force_retrain=True)
    with get_conn() as conn:
        _log_audit(conn, "administrator", "MODEL_RETRAIN_AND_SIGN", info["model_id"], "verified", info)
    return {"status": "retrained", "model": info}


@app.get("/api/models")
def get_models() -> dict[str, Any]:
    with get_conn() as conn:
        rows = [
            dict(r)
            for r in conn.execute("SELECT * FROM model_registry ORDER BY created_at DESC").fetchall()
        ]
    return {"models": rows}


@app.get("/api/incidents")
def list_incidents(status: str = Query("all")) -> dict[str, Any]:
    with get_conn() as conn:
        if status == "all":
            rows = conn.execute("SELECT * FROM security_incidents ORDER BY id DESC").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM security_incidents WHERE status = ? ORDER BY id DESC",
                (status,),
            ).fetchall()

    incidents = []
    for r in rows:
        d = dict(r)
        d["ai_analysis"] = json.loads(d.pop("ai_analysis_json")) if d["ai_analysis_json"] else None
        incidents.append(d)
    return {"incidents": incidents, "total": len(incidents)}


@app.post("/api/incidents/{incident_key}/analyze")
async def trigger_incident_analysis(incident_key: str) -> dict[str, Any]:
    analysis = await analyze_incident(incident_key)
    if not analysis:
        raise HTTPException(status_code=404, detail="Incident not found")
    with get_conn() as conn:
        _log_audit(conn, "ai-defense-copilot", "INCIDENT_AI_ANALYSIS", incident_key, "completed", {"profile": analysis["attacker_profile"]})
    return {"incident_key": incident_key, "ai_analysis": analysis}


@app.post("/api/incidents/{incident_key}/resolve")
def resolve_incident(incident_key: str) -> dict[str, Any]:
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE security_incidents SET status = 'resolved' WHERE incident_key = ?",
            (incident_key,),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Incident not found")
        aidre = recompute_aidre_level(conn, now_iso)
        _log_audit(conn, "administrator", "INCIDENT_RESOLVED", incident_key, "resolved", {"aidre_level": aidre})
    return {"incident_key": incident_key, "status": "resolved", "aidre_level": aidre}


@app.get("/api/gateways")
def list_gateways() -> dict[str, Any]:
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM gateways_sensors").fetchall()]
        blocked = [dict(r) for r in conn.execute("SELECT * FROM blocked_ips ORDER BY created_at DESC").fetchall()]
    return {"gateways": rows, "blocked_ips": blocked}


@app.get("/api/segments")
def list_segments() -> dict[str, Any]:
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM network_segments").fetchall()]
    return {"segments": rows}


@app.get("/api/threat-intel")
def list_threat_intel() -> dict[str, Any]:
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM threat_intel ORDER BY confidence DESC").fetchall()]
    return {"indicators": rows}


@app.get("/api/policies")
def list_policies() -> dict[str, Any]:
    with get_conn() as conn:
        active_policy = get_system_value(conn, "active_policy", "baseline")
        aidre_level = int(get_system_value(conn, "aidre_level", "2"))
        approvals = [
            dict(r)
            for r in conn.execute("SELECT * FROM policies_approvals ORDER BY created_at DESC").fetchall()
        ]
        blocked = [
            dict(r)
            for r in conn.execute("SELECT * FROM blocked_ips ORDER BY created_at DESC").fetchall()
        ]
    return {
        "active_policy": active_policy,
        "aidre_level": aidre_level,
        "approvals": approvals,
        "blocked_ips": blocked,
    }


@app.post("/api/policies/active")
def switch_active_policy(req: PolicySwitchRequest) -> dict[str, Any]:
    if req.policy not in ("baseline", "strict", "lockdown"):
        raise HTTPException(status_code=400, detail="Policy must be baseline, strict, or lockdown")
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        set_system_value(conn, "active_policy", req.policy, now_iso)
        _log_audit(conn, "administrator", "POLICY_ACTIVATE", req.policy, "active", {})
    return {"active_policy": req.policy}


@app.post("/api/policies/approvals/{approval_id}/decide")
def decide_approval(approval_id: str, req: ApprovalDecisionRequest) -> dict[str, Any]:
    if req.decision not in ("approved", "rejected"):
        raise HTTPException(status_code=400, detail="Decision must be approved or rejected")
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM policies_approvals WHERE id = ?", (approval_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Approval not found")
        conn.execute(
            "UPDATE policies_approvals SET status = ?, decided_at = ? WHERE id = ?",
            (req.decision, now_iso, approval_id),
        )
        if req.decision == "approved" and row["proposed_action"] == "block_ip":
            until = (now_dt + timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
            conn.execute(
                """
                INSERT OR REPLACE INTO blocked_ips (ip, reason, blocked_until, strike_count, created_at)
                VALUES (?, ?, ?, 5, ?)
                """,
                (row["target"], f"Approved Guardrail: {row['title']}", until, now_iso),
            )
        elif req.decision == "approved" and row["proposed_action"] == "escalate_strict":
            set_system_value(conn, "active_policy", "strict", now_iso)

        _log_audit(
            conn,
            "administrator",
            f"GUARDRAIL_{req.decision.upper()}",
            row["target"],
            req.decision,
            {"approval_id": approval_id, "action": row["proposed_action"]},
        )
    return {"id": approval_id, "status": req.decision}


@app.get("/api/audit-trail")
def list_audit_trail(limit: int = Query(100, le=500)) -> dict[str, Any]:
    with get_conn() as conn:
        rows = []
        for r in conn.execute("SELECT * FROM audit_trail ORDER BY id DESC LIMIT ?", (limit,)).fetchall():
            d = dict(r)
            d["details"] = json.loads(d.pop("details_json"))
            rows.append(d)
    return {"entries": rows}


@app.get("/api/reports/export")
def export_report(format: str = Query("json")) -> Any:
    with get_conn() as conn:
        events = [dict(r) for r in conn.execute("SELECT * FROM telemetry_events ORDER BY id DESC LIMIT 500").fetchall()]
        incidents = [dict(r) for r in conn.execute("SELECT * FROM security_incidents ORDER BY id DESC").fetchall()]

    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["event_id", "occurred_at", "sensor", "event_type", "severity", "src_ip", "dst_port", "signature"])
        for e in events:
            writer.writerow([e["event_id"], e["occurred_at"], e["sensor"], e["event_type"], e["severity"], e["src_ip"], e["dst_port"], e["signature"]])
        return PlainTextResponse(
            buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=ai-ngfw-telemetry.csv"},
        )

    return {"exported_at": datetime.now(timezone.utc).isoformat(), "incidents": incidents, "events_count": len(events), "events": events}


@app.get("/api/simulate/scenarios")
def list_scenarios() -> dict[str, Any]:
    return {
        "scenarios": [
            {
                "id": k,
                "name": v["name"],
                "description": v["description"],
                "src_ip": v["src_ip"],
                "request_count": len(v["requests"]),
            }
            for k, v in SCENARIOS.items()
        ]
    }


@app.post("/api/simulate/run")
def run_sim(req: SimulateRequest) -> dict[str, Any]:
    try:
        res = run_simulation(req.scenario_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    with get_conn() as conn:
        _log_audit(
            conn,
            "red-team-simulator",
            "SIMULATE_AI_ATTACK_WAVE",
            req.scenario_id,
            "completed",
            {"blocked": res["blocked_count"], "total": res["total_requests"]},
        )
    return res


@app.post("/api/proxy/inspect")
def custom_inspect(req: CustomInspectRequest) -> dict[str, Any]:
    return inspect_http_request(
        method=req.method,
        uri=req.uri,
        src_ip=req.src_ip,
        user_agent=req.user_agent,
        headers={},
        body=req.body,
    )


@app.api_route("/proxy/{full_path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def reverse_proxy_waf(full_path: str, request: Request) -> JSONResponse:
    raw_body = (await request.body()).decode("utf-8", errors="ignore")
    query = f"?{request.url.query}" if request.url.query else ""
    uri = f"/{full_path}{query}"
    client_ip = request.headers.get("x-forwarded-for", request.client.host if request.client else "127.0.0.1")
    ua = request.headers.get("user-agent", "")
    result = inspect_http_request(
        method=request.method,
        uri=uri,
        src_ip=client_ip,
        user_agent=ua,
        headers=dict(request.headers),
        body=raw_body,
    )
    if result["http_status"] == 403:
        return JSONResponse(
            status_code=403,
            content={
                "blocked": True,
                "reason": result["signature"],
                "event_id": result["event_id"],
                "correlation_id": result["correlation_id"],
                "ml_anomaly_score": result["ml_prediction"]["anomaly_score"],
            },
        )
    return JSONResponse(
        status_code=result["http_status"],
        content={
            "allowed": result["http_status"] < 400,
            "upstream": "protected-target",
            "uri": uri,
            "inspection": result,
        },
    )


@app.api_route("/target/{full_path:path}", methods=["GET", "POST"])
async def protected_upstream_target(full_path: str) -> dict[str, Any]:
    return {"service": "protected-demo-app", "path": f"/{full_path}", "status": "healthy"}
