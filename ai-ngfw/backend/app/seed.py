from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from .db import get_conn, json_dumps, set_system_value
from .ml_engine import anomaly_engine


def _id(prefix: str, s: str) -> str:
    return f"{prefix}_{hashlib.sha256(s.encode('utf-8')).hexdigest()[:14]}"


def seed_if_empty() -> None:
    anomaly_engine.ensure_trained_model()

    with get_conn() as conn:
        existing = conn.execute("SELECT COUNT(*) AS c FROM telemetry_events").fetchone()["c"]
        if existing > 0:
            return

        now = datetime.now(timezone.utc)
        now_iso = now.strftime("%Y-%m-%d %H:%M:%S")

        set_system_value(conn, "active_policy", "baseline", now_iso)
        set_system_value(conn, "aidre_level", "2", now_iso)

        # Gateways & WAF Sensors (1 App WAF telemetry source listed separately + optional sensors)
        conn.execute(
            """
            INSERT INTO gateways_sensors (id, name, kind, mode, listen_addr, upstream, status, events_count, last_heartbeat)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "gw_api_waf_8080",
                "ai-ngfw-api-waf",
                "App WAF Sensor",
                "reverse_proxy_http_inspection",
                "127.0.0.1:8080",
                "http://127.0.0.1:8080/target",
                "online",
                28,
                now_iso,
            ),
        )

        # Network Segments
        segments = [
            ("seg_dmz_api", "Public API Edge / Reverse Proxy", "0.0.0.0/0 -> 127.0.0.1:8080", "DMZ-Edge", "high", "inline_waf_ml", "80, 443, 8080"),
            ("seg_ai_plane", "LLM & Inference Endpoints", "10.20.4.0/24", "AI-Inference", "critical", "strict_prompt_guard", "8000, 8080"),
            ("seg_internal", "Internal Core Services", "10.24.0.0/16", "Trusted-Core", "low", "baseline_telemetry", "443, 5432"),
        ]
        conn.executemany(
            """
            INSERT INTO network_segments (id, name, cidr, zone, risk_tier, protection_mode, inspected_ports)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            segments,
        )

        # Threat Intelligence Indicators
        threat_rows = [
            ("ti_01", "93.123.109.165", "ipv4", "Autonomous Cloud Creds & WAF Probe", 96, "AI-NGFW Behavioral Feed", now_iso, 1),
            ("ti_02", "43.128.100.147", "ipv4", "AI Recon Swarm / Sensitive Path Enum", 92, "Suricata + ML Correlator", now_iso, 1),
            ("ti_03", "93.123.109.166", "ipv4", "WordPress Plugin Enumeration Bot", 88, "Suricata Passive Recon", now_iso, 1),
            ("ti_04", "102.135.10.15", "ipv4", "Scanner User-Agent & Burst Probe", 84, "Gateway Telemetry", now_iso, 1),
            ("ti_05", "169.254.169.254", "ipv4", "Cloud Metadata SSRF Target", 99, "AIDRE Guardrail", now_iso, 1),
        ]
        conn.executemany(
            """
            INSERT INTO threat_intel (id, indicator, indicator_type, category, confidence, source, first_seen, active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            threat_rows,
        )

        # Initial Telemetry + ML Predictions + Correlated Incidents matching the screenshots
        samples = [
            ("gateway", "alert", 3, "93.123.109.165", "/.aws/credentials", "AI-NGFW Repeated WAF Violations Temporarily Blocked", ["200005", "200006", "200008"], 0, 0.7412, "suspicious", "alert", 26.0, 0.91),
            ("gateway", "alert", 3, "43.128.100.147", "/app/etc/env.php", "AI-NGFW ML Anomaly Detected (score 0.6743)", ["200005"], 5, 0.6743, "suspicious", "alert", 23.0, 0.87),
            ("gateway", "alert", 3, "43.128.100.147", "/configuration.php", "AI-NGFW API WAF Unknown-Route Burst Blocked", ["200006"], 6, 0.6690, "suspicious", "alert", 22.0, 0.86),
            ("gateway", "alert", 3, "43.128.100.147", "/wp-content/debug.log", "AI-NGFW API WAF Unknown-Route Burst Blocked", ["200006"], 5, 0.6634, "suspicious", "alert", 21.0, 0.86),
            ("gateway", "alert", 3, "43.128.100.147", "/wp-config.php~", "AI-NGFW API WAF Unknown-Route Burst Blocked", ["200005"], 4, 0.6575, "suspicious", "alert", 20.0, 0.85),
            ("gateway", "alert", 2, "43.128.100.147", "/wp-config.php.bak", "AI-NGFW ML Anomaly Detected (score 0.6512)", ["200005"], 4, 0.6512, "suspicious", "alert", 19.0, 0.84),
            ("suricata", "alert", 2, "43.128.100.147", "/_profiler/phpinfo", "AI-NGFW Passive Recon Sensitive Path Probe (/_profiler/phpinfo)", ["200006"], 2, 0.5785, "benign", "allow", 8.0, 0.75),
            ("suricata", "alert", 2, "43.128.100.147", "/.env", "AI-NGFW Passive Recon Sensitive Path Probe (/.env)", ["200005"], 2, 0.6310, "suspicious", "alert", 12.0, 0.78),
            ("suricata", "alert", 2, "93.123.109.166", "/wp-content/plugins/ays-chatgpt-assistant/readme.txt", "AI-NGFW Passive Recon Sensitive Path Probe (/wp-content/plugins/ays-chatgpt-assistant/readme.txt)", ["200008"], 3, 0.6569, "suspicious", "alert", 15.0, 0.80),
            ("suricata", "alert", 2, "93.123.109.166", "/wp-content/plugins/litespeed-cache/readme.txt", "AI-NGFW Passive Recon Sensitive Path Probe (/wp-content/plugins/litespeed-cache/readme.txt)", ["200008"], 3, 0.6420, "suspicious", "alert", 14.0, 0.79),
            ("suricata", "alert", 2, "93.123.109.166", "/actuator/env", "AI-NGFW Passive Recon Sensitive Path Probe (/actuator/env)", ["200006"], 2, 0.6380, "suspicious", "alert", 13.0, 0.77),
            ("suricata", "alert", 2, "93.123.109.166", "/config.json", "AI-NGFW Passive Recon Sensitive Path Probe (/config.json)", ["200005"], 2, 0.6290, "suspicious", "alert", 11.0, 0.74),
            ("suricata", "alert", 2, "93.123.109.166", "/.git/HEAD", "AI-NGFW Passive Recon Sensitive Path Probe (/.git/HEAD)", ["200005"], 2, 0.6410, "suspicious", "alert", 12.0, 0.76),
            ("gateway", "alert", 2, "102.135.10.15", "/swagger-ui/index.html", "AI-NGFW API Documentation Endpoint Blocked", ["200007"], 1, 0.6240, "suspicious", "alert", 9.0, 0.67),
            ("suricata", "alert", 2, "102.135.10.15", "/api/v1/users", "AI-NGFW WAF Scanner User-Agent Detected", ["200008"], 1, 0.6480, "suspicious", "alert", 16.0, 0.72),
            ("gateway", "allow", 1, "10.24.8.15", "/target/products", "HTTP Request Allowed", [], 0, 0.2840, "benign", "allow", 3.0, 0.00),
            ("gateway", "allow", 1, "10.24.8.15", "/target/portfolio", "HTTP Request Allowed", [], 0, 0.3120, "benign", "allow", 4.0, 0.00),
            ("gateway", "allow", 1, "10.24.8.15", "/target/health", "HTTP Request Allowed", [], 0, 0.2410, "benign", "allow", 2.0, 0.00),
        ]

        for idx, row in enumerate(samples):
            sensor, ev_type, sev, src_ip, url, sig, rule_ids, burst, ml_score, cls, adv, rpm, fail_r = row
            ts = (now - timedelta(seconds=idx * 18)).strftime("%Y-%m-%d %H:%M:%S")
            ev_id = _id("evt_waf", f"seed-{idx}-{src_ip}-{url}")
            corr_id = _id("corr", f"{src_ip}-{sig[:36]}")
            pred_id = _id("pred", f"seed-{idx}-{src_ip}-{url}")

            meta = {
                "http": {
                    "method": "GET",
                    "url": url,
                    "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
                    "matched_rule_ids": rule_ids,
                    "unknown_path_burst_count": burst,
                    "status_code": 403 if ev_type == "alert" else 200,
                    "upstream": "http://127.0.0.1:8080/target",
                }
            }
            prov = {
                "sensor": "ai-ngfw-api-waf" if sensor == "gateway" else "ai-ngfw-suricata",
                "mode": "reverse_proxy_http_inspection",
                "policy": "baseline",
                "hmac_verified": True,
            }

            conn.execute(
                """
                INSERT INTO telemetry_events (
                    event_id, correlation_id, sensor, sensor_source_id, event_type, severity,
                    src_ip, src_port, dst_ip, dst_port, protocol, signature,
                    classification, advisory_action, occurred_at, metadata_json, provenance_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ev_id,
                    corr_id,
                    sensor,
                    "gw_api_waf_8080" if sensor == "gateway" else "suricata_inline_01",
                    ev_type,
                    sev,
                    src_ip,
                    "-",
                    "127.0.0.1",
                    8080,
                    "tcp",
                    sig,
                    cls,
                    adv,
                    ts,
                    json_dumps(meta),
                    json_dumps(prov),
                ),
            )

            conn.execute(
                """
                INSERT INTO ml_predictions (
                    prediction_id, event_id, occurred_at, source_badge, src_ip, dst_port,
                    method, path, req_per_min, fail_ratio, model_name, anomaly_score,
                    classification, advisory_action, features_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pred_id,
                    ev_id,
                    ts,
                    "Live :8080",
                    src_ip,
                    8080,
                    "GET",
                    url,
                    rpm,
                    fail_r,
                    "isolation-forest-fallback v0.1.0",
                    ml_score,
                    cls,
                    adv,
                    json_dumps({"req_per_min": rpm, "fail_ratio": fail_r}),
                ),
            )

            if ev_type == "alert":
                inc_key = _id("inc", f"{src_ip}-{sig}")
                inc_sev = "high" if sev >= 3 else "medium"
                existing_inc = conn.execute(
                    "SELECT incident_key FROM security_incidents WHERE incident_key = ?",
                    (inc_key,),
                ).fetchone()
                if existing_inc:
                    conn.execute(
                        "UPDATE security_incidents SET event_count = event_count + 1 WHERE incident_key = ?",
                        (inc_key,),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO security_incidents (
                            incident_key, correlation_id, title, severity, status,
                            src_ip, sensor, event_count, first_seen, last_seen, ai_status
                        ) VALUES (?, ?, ?, ?, 'open', ?, ?, 1, ?, ?, 'Not analyzed')
                        """,
                        (inc_key, corr_id, sig, inc_sev, src_ip, sensor, ts, ts),
                    )

        # Audit Trail entries
        audits = [
            ("aud_01", "system", "MODEL_HMAC_VERIFY", "mdl_isoforest_v010", "verified", {"algorithm": "HMAC-SHA256"}, now_iso),
            ("aud_02", "aidre-guard", "RISK_STATE_ESCALATE", "Level 2", "applied", {"trigger": "correlated_waf_burst"}, now_iso),
            ("aud_03", "administrator", "POLICY_ACTIVATE", "baseline", "active", {"mode": "reverse_proxy_http_inspection"}, now_iso),
        ]
        conn.executemany(
            """
            INSERT INTO audit_trail (audit_id, actor, action, target, outcome, details_json, occurred_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [(a[0], a[1], a[2], a[3], a[4], json_dumps(a[5]), a[6]) for a in audits],
        )
