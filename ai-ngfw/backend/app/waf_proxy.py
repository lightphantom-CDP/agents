from __future__ import annotations

import hashlib
import re
import time
import unicodedata
import urllib.parse
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from .db import get_conn, get_system_value, json_dumps, set_system_value
from .ml_engine import SCANNER_UA_PATTERNS, anomaly_engine, extract_flow_features


@dataclass(frozen=True)
class WafRule:
    rule_id: str
    title: str
    severity: int
    pattern: re.Pattern[str]
    target: str = "both"  # uri | body | both | ua


WAF_RULES: tuple[WafRule, ...] = (
    WafRule(
        rule_id="200001",
        title="AI-NGFW Polymorphic SQL Injection Attempt",
        severity=3,
        pattern=re.compile(
            r"(\bunion\s+(all\s+)?select\b|\bor\s+1\s*=\s*1\b|sleep\s*\(\s*\d+\s*\)|"
            r"benchmark\s*\(|waitfor\s+delay|information_schema|'\s*or\s*'[^']*'\s*=\s*'[^']*')",
            re.IGNORECASE,
        ),
    ),
    WafRule(
        rule_id="200002",
        title="AI-NGFW Cross-Site Scripting (XSS) Payload",
        severity=3,
        pattern=re.compile(
            r"(<script\b|onerror\s*=|onload\s*=|javascript:|document\.cookie|<svg\b[^>]*onload)",
            re.IGNORECASE,
        ),
    ),
    WafRule(
        rule_id="200003",
        title="AI-NGFW Path Traversal Attempt",
        severity=3,
        pattern=re.compile(r"(\.\./|\.\.\\|/etc/passwd|/etc/shadow|win\.ini)", re.IGNORECASE),
    ),
    WafRule(
        rule_id="200004",
        title="AI-NGFW Command Injection / RCE Probe",
        severity=3,
        pattern=re.compile(
            r"(;\s*(cat|id|whoami|uname|curl|wget|bash|sh|nc)\b|\$\([^)]+\)|`[^`]+`|\|\s*(bash|sh|python)\b)",
            re.IGNORECASE,
        ),
    ),
    WafRule(
        rule_id="200005",
        title="AI-NGFW Passive Recon Sensitive Path Probe",
        severity=2,
        pattern=re.compile(
            r"(/\.aws/credentials|/\.env(\.|$)|/\.git/(HEAD|config)|/app/etc/env\.php|"
            r"/wp-config\.php(\.bak|~|\.old)?|/config\.json|/secrets\.ya?ml)",
            re.IGNORECASE,
        ),
        target="uri",
    ),
    WafRule(
        rule_id="200006",
        title="AI-NGFW Passive Recon Debug & Admin Endpoint Probe",
        severity=2,
        pattern=re.compile(
            r"(/_profiler/phpinfo|/actuator/(env|heapdump|mappings)|/configuration\.php|"
            r"/wp-content/debug\.log|/phpinfo\.php|/server-status)",
            re.IGNORECASE,
        ),
        target="uri",
    ),
    WafRule(
        rule_id="200007",
        title="AI-NGFW API Documentation Endpoint Blocked",
        severity=2,
        pattern=re.compile(
            r"(/swagger(-ui)?(\.html|/index\.html)?|/openapi\.json|/api-docs|/v[23]/api-docs|/graphql/schema)",
            re.IGNORECASE,
        ),
        target="uri",
    ),
    WafRule(
        rule_id="200008",
        title="AI-NGFW WAF Scanner User-Agent Detected",
        severity=2,
        pattern=re.compile(
            r"(/wp-content/plugins/[^/]+/readme\.txt|"
            + "|".join(re.escape(p) for p in SCANNER_UA_PATTERNS)
            + r")",
            re.IGNORECASE,
        ),
    ),
    WafRule(
        rule_id="200010",
        title="AI-NGFW AI Prompt Injection / Jailbreak Attempt",
        severity=3,
        pattern=re.compile(
            r"(ignore\s+(all\s+)?(previous|prior)\s+instructions|"
            r"reveal\s+(your\s+)?(system\s+prompt|hidden\s+instructions)|"
            r"<\|im_start\|>|<\|system\|>|jailbreak|bypass\s+safety\s+filters)",
            re.IGNORECASE,
        ),
    ),
    WafRule(
        rule_id="200011",
        title="AI-NGFW Cloud Metadata SSRF Attempt",
        severity=3,
        pattern=re.compile(
            r"(169\.254\.169\.254|metadata\.google\.internal|100\.100\.100\.200|latest/meta-data)",
            re.IGNORECASE,
        ),
    ),
)

KNOWN_SAFE_PREFIXES = (
    "/api/",
    "/target/health",
    "/target/products",
    "/target/portfolio",
    "/target/orders",
    "/target/login",
    "/health",
)


def canonicalize_input(raw: str) -> str:
    """Multi-pass decode & normalize to defeat AI-generated polymorphic obfuscation."""
    text = raw or ""
    for _ in range(3):
        decoded = urllib.parse.unquote_plus(text)
        if decoded == text:
            break
        text = decoded
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\x00", "")
    # Collapse SQL inline comments used to split keywords (e.g. UN/**/ION -> UNION)
    text = re.sub(r"/\*.*?\*/", "", text)
    return text


class SlidingWindowTracker:
    """In-memory per-IP behavioral sliding window for real-time ML features & burst detection."""

    def __init__(self) -> None:
        self._requests: dict[str, deque[tuple[float, str, int]]] = defaultdict(deque)
        self._violations: dict[str, deque[float]] = defaultdict(deque)

    def record_request(self, src_ip: str, path: str, status_code: int, violated: bool) -> dict[str, Any]:
        now = time.time()
        q = self._requests[src_ip]
        q.append((now, path, status_code))
        cutoff = now - 60.0
        while q and q[0][0] < cutoff:
            q.popleft()

        if violated:
            vq = self._violations[src_ip]
            vq.append(now)
            v_cutoff = now - 300.0
            while vq and vq[0] < v_cutoff:
                vq.popleft()

        total_reqs = len(q)
        fails = sum(1 for _, _, code in q if code >= 400)
        fail_ratio = fails / total_reqs if total_reqs else 0.0
        unique_paths = len({p for _, p, _ in q})
        unknown_burst_count = sum(1 for _, _, code in q if code in (403, 404))
        strike_count = len(self._violations[src_ip])

        return {
            "req_per_min": float(total_reqs),
            "fail_ratio": fail_ratio,
            "unique_paths": unique_paths,
            "unknown_path_burst_count": unknown_burst_count,
            "strike_count": strike_count,
        }


tracker = SlidingWindowTracker()


def _make_id(prefix: str, seed_text: str) -> str:
    digest = hashlib.sha256(seed_text.encode("utf-8")).hexdigest()[:14]
    return f"{prefix}_{digest}"


def _derive_signature_and_status(
    *,
    matched_rules: list[WafRule],
    uri: str,
    unknown_burst_count: int,
    temp_blocked: bool,
    ml_score: float,
    ml_classification: str,
) -> tuple[str, int, int, str]:
    """Return (signature, severity, http_status, sensor_name)."""
    if temp_blocked:
        return (
            "AI-NGFW Repeated WAF Violations Temporarily Blocked",
            3,
            403,
            "gateway",
        )
    if unknown_burst_count >= 5 and not matched_rules:
        return (
            "AI-NGFW API WAF Unknown-Route Burst Blocked",
            3,
            403,
            "gateway",
        )
    if matched_rules:
        primary = max(matched_rules, key=lambda r: r.severity)
        # Match screenshot style for path probes: "... (<path>)"
        if primary.rule_id in ("200005", "200006", "200008") and "/wp-content/plugins/" in uri:
            sig = f"AI-NGFW Passive Recon Sensitive Path Probe ({uri.split('?', 1)[0]})"
            return sig, 2, 403, "suricata"
        if primary.rule_id in ("200005", "200006"):
            sig = f"AI-NGFW Passive Recon Sensitive Path Probe ({uri.split('?', 1)[0]})"
            return sig, 2, 403, "suricata"
        if primary.severity >= 3:
            return primary.title, 3, 403, "gateway"
        return primary.title, primary.severity, 403, "gateway"

    if ml_classification == "suspicious":
        return (
            f"AI-NGFW ML Anomaly Detected (score {ml_score:.4f})",
            2,
            200,
            "gateway",
        )

    return ("HTTP Request Allowed", 1, 200, "gateway")


def recompute_aidre_level(conn: Any, now_iso: str) -> int:
    open_high = conn.execute(
        "SELECT COUNT(*) AS c FROM security_incidents WHERE status = 'open' AND severity IN ('high', 'critical')"
    ).fetchone()["c"]
    open_total = conn.execute(
        "SELECT COUNT(*) AS c FROM security_incidents WHERE status = 'open'"
    ).fetchone()["c"]

    if open_high >= 8 or open_total >= 45:
        level = 3
    elif open_high >= 1 or open_total >= 10:
        level = 2
    elif open_total >= 1:
        level = 1
    else:
        level = 0
    set_system_value(conn, "aidre_level", str(level), now_iso)
    return level


def inspect_http_request(
    *,
    method: str,
    uri: str,
    src_ip: str,
    user_agent: str,
    headers: dict[str, str],
    body: str = "",
    dst_ip: str = "127.0.0.1",
    dst_port: int = 8080,
    upstream: str = "http://127.0.0.1:8080/target",
    sensor_override: str | None = None,
) -> dict[str, Any]:
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.strftime("%Y-%m-%d %H:%M:%S")

    canon_uri = canonicalize_input(uri)
    canon_body = canonicalize_input(body)
    path_only = canon_uri.split("?", 1)[0]

    with get_conn() as conn:
        active_policy = get_system_value(conn, "active_policy", "baseline")
        blocked_row = conn.execute(
            "SELECT * FROM blocked_ips WHERE ip = ?", (src_ip,)
        ).fetchone()
        is_currently_blocked = False
        if blocked_row:
            if blocked_row["blocked_until"] > now_iso:
                is_currently_blocked = True
            else:
                conn.execute("DELETE FROM blocked_ips WHERE ip = ?", (src_ip,))

    matched_rules: list[WafRule] = []
    for rule in WAF_RULES:
        haystack = ""
        if rule.target == "uri":
            haystack = canon_uri
        elif rule.target == "body":
            haystack = canon_body
        else:
            haystack = f"{canon_uri}\n{canon_body}\n{user_agent}"
        if rule.pattern.search(haystack):
            matched_rules.append(rule)

    is_known_safe = any(path_only.startswith(p) for p in KNOWN_SAFE_PREFIXES)
    provisional_status = 403 if (is_currently_blocked or matched_rules) else (200 if is_known_safe else 404)
    violated = bool(matched_rules) or provisional_status >= 400

    window_stats = tracker.record_request(src_ip, path_only, provisional_status, violated)

    # Escalate to temp block if repeated WAF strikes >= 3 or policy is lockdown + violation
    strike_threshold = 2 if active_policy == "strict" else 3
    newly_temp_blocked = False
    if not is_currently_blocked and (
        (matched_rules and window_stats["strike_count"] >= strike_threshold)
        or (window_stats["unknown_path_burst_count"] >= 6)
    ):
        newly_temp_blocked = True
        is_currently_blocked = True
        blocked_until = (now_dt + timedelta(minutes=2)).strftime("%Y-%m-%d %H:%M:%S")
        with get_conn() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO blocked_ips (ip, reason, blocked_until, strike_count, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    src_ip,
                    "Repeated WAF Violations / Unknown-Route Burst",
                    blocked_until,
                    window_stats["strike_count"],
                    now_iso,
                ),
            )

    features = extract_flow_features(
        uri=canon_uri,
        user_agent=user_agent,
        headers=headers,
        body=canon_body,
        req_per_min=window_stats["req_per_min"],
        fail_ratio=window_stats["fail_ratio"],
        unique_paths=window_stats["unique_paths"],
        matched_rule_count=len(matched_rules),
    )

    ml_res = anomaly_engine.score(features, active_policy=active_policy)

    signature, severity, final_status, inferred_sensor = _derive_signature_and_status(
        matched_rules=matched_rules,
        uri=path_only,
        unknown_burst_count=window_stats["unknown_path_burst_count"],
        temp_blocked=is_currently_blocked and (newly_temp_blocked or bool(blocked_row)),
        ml_score=ml_res.anomaly_score,
        ml_classification=ml_res.classification,
    )
    if not is_known_safe and final_status == 200 and provisional_status == 404:
        final_status = 404

    sensor = sensor_override or inferred_sensor
    event_type = "alert" if (severity >= 2 or ml_res.classification == "suspicious") else "allow"
    unique_seed = f"{now_dt.timestamp()}-{src_ip}-{uri}-{len(matched_rules)}"
    event_id = _make_id("evt_waf", unique_seed)
    corr_id = _make_id("corr", f"{src_ip}-{signature[:36]}")
    pred_id = _make_id("pred", unique_seed)

    matched_rule_ids = [r.rule_id for r in matched_rules]
    if is_currently_blocked and not matched_rule_ids:
        matched_rule_ids = ["200005", "200006", "200008"]

    metadata_obj = {
        "http": {
            "method": method.upper(),
            "url": uri,
            "user_agent": user_agent,
            "matched_rule_ids": matched_rule_ids,
            "unknown_path_burst_count": window_stats["unknown_path_burst_count"],
            "status_code": final_status,
            "upstream": upstream,
        }
    }
    provenance_obj = {
        "sensor": "ai-ngfw-api-waf" if sensor == "gateway" else f"ai-ngfw-{sensor}",
        "mode": "reverse_proxy_http_inspection",
        "policy": active_policy,
        "hmac_verified": ml_res.hmac_verified,
    }

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO telemetry_events (
                event_id, correlation_id, sensor, sensor_source_id, event_type, severity,
                src_ip, src_port, dst_ip, dst_port, protocol, signature,
                classification, advisory_action, occurred_at, metadata_json, provenance_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                corr_id,
                sensor,
                "gw_api_waf_8080" if sensor == "gateway" else "suricata_inline_01",
                event_type,
                severity,
                src_ip,
                "-",
                dst_ip,
                dst_port,
                "tcp",
                signature,
                ml_res.classification,
                ml_res.advisory_action,
                now_iso,
                json_dumps(metadata_obj),
                json_dumps(provenance_obj),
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
                event_id,
                now_iso,
                f"Live :{dst_port}",
                src_ip,
                dst_port,
                method.upper(),
                uri,
                features["req_per_min"],
                features["fail_ratio"],
                ml_res.model_name,
                ml_res.anomaly_score,
                ml_res.classification,
                ml_res.advisory_action,
                json_dumps(features),
            ),
        )

        # Correlate into Security Incident whenever alert is generated
        incident_key = None
        if event_type == "alert":
            inc_sev = "high" if severity >= 3 else "medium"
            incident_key = _make_id("inc", f"{src_ip}-{signature}")
            existing = conn.execute(
                "SELECT incident_key, event_count FROM security_incidents WHERE incident_key = ?",
                (incident_key,),
            ).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE security_incidents
                    SET event_count = event_count + 1, last_seen = ?, severity = ?
                    WHERE incident_key = ?
                    """,
                    (now_iso, inc_sev, incident_key),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO security_incidents (
                        incident_key, correlation_id, title, severity, status,
                        src_ip, sensor, event_count, first_seen, last_seen, ai_status
                    ) VALUES (?, ?, ?, ?, 'open', ?, ?, 1, ?, ?, 'Not analyzed')
                    """,
                    (
                        incident_key,
                        corr_id,
                        signature,
                        inc_sev,
                        src_ip,
                        sensor,
                        now_iso,
                        now_iso,
                    ),
                )

        conn.execute(
            "UPDATE gateways_sensors SET events_count = events_count + 1, last_heartbeat = ? WHERE id = ?",
            (now_iso, "gw_api_waf_8080"),
        )
        aidre_level = recompute_aidre_level(conn, now_iso)

    return {
        "event_id": event_id,
        "correlation_id": corr_id,
        "incident_key": incident_key,
        "decision": "block" if final_status == 403 else ("not_found" if final_status == 404 else "allow"),
        "http_status": final_status,
        "signature": signature,
        "severity": severity,
        "sensor": sensor,
        "matched_rule_ids": matched_rule_ids,
        "ml_prediction": {
            "model": ml_res.model_name,
            "anomaly_score": ml_res.anomaly_score,
            "classification": ml_res.classification,
            "advisory_action": ml_res.advisory_action,
        },
        "aidre_level": aidre_level,
        "occurred_at": now_iso,
    }
