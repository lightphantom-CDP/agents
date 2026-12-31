from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import httpx

from .config import settings
from .db import get_conn, json_dumps


def _deterministic_ai_analysis(
    incident: dict[str, Any],
    related_events: list[dict[str, Any]],
) -> dict[str, Any]:
    title = incident["title"]
    src_ip = incident["src_ip"]
    event_count = incident["event_count"]

    if "Unknown-Route Burst" in title or "Sensitive Path Probe" in title:
        attacker_type = "Autonomous AI Recon / Enumeration Agent"
        mitre = ["T1595.003 - Active Scanning: Wordlist Scanning", "T1552.001 - Unsecured Credentials"]
        summary = (
            f"Source {src_ip} executed automated high-velocity path enumeration ({event_count} correlated event(s)) "
            "targeting sensitive secrets, debug endpoints, or WordPress plugin manifests. "
            "This pattern matches LLM-orchestrated recon agents pivoting across common web/cloud misconfigurations."
        )
        mitigation = "Enforce AIDRE temporary subnet/IP block + enable strict unknown-route burst threshold (5 req/60s)."
        recommended_action = "block_ip"
        confidence = 0.93
    elif "Repeated WAF Violations" in title:
        attacker_type = "Adaptive AI Exploitation Bot"
        mitre = ["T1190 - Exploit Public-Facing Application", "T1027 - Obfuscated Files or Information"]
        summary = (
            f"Source {src_ip} triggered repeated WAF violations across multiple signature families ({event_count} event(s)). "
            "AIDRE Guard escalated risk state and applied temporary reverse-proxy blocking to halt iterative AI payload mutation."
        )
        mitigation = "Promote temporary block to persistent Policy Approval and require browser attestation / mTLS."
        recommended_action = "escalate_strict"
        confidence = 0.96
    elif "Prompt Injection" in title:
        attacker_type = "Adversarial LLM / Prompt Injection Probe"
        mitre = ["AML.T0051 - LLM Prompt Injection", "AML.T0048 - Societal / Guardrail Bypass"]
        summary = (
            f"Source {src_ip} attempted adversarial prompt injection or system-prompt extraction against protected AI endpoints. "
            "Semantic canonicalizer + Rule 200010 intercepted the payload prior to upstream forwarding."
        )
        mitigation = "Keep strict AI input sanitization active and isolate source IP into Quarantine segment."
        recommended_action = "block_ip"
        confidence = 0.95
    elif "ML Anomaly" in title:
        attacker_type = "Stealth Behavioral Anomaly (Low-and-Slow AI Bot)"
        mitre = ["T1071.001 - Application Layer Protocol: Web Protocols", "T1595 - Active Scanning"]
        summary = (
            f"IsolationForest behavioral model flagged {src_ip} due to elevated request cadence, high 4xx failure ratio, "
            "and automated header fingerprint despite evading static regex rules."
        )
        mitigation = "Monitor flow in strict mode and add adaptive rate limit (10 req/min) for source IP."
        recommended_action = "rate_limit"
        confidence = 0.87
    else:
        attacker_type = "Automated Scanner / API Abuse Client"
        mitre = ["T1190 - Exploit Public-Facing Application"]
        summary = (
            f"Source {src_ip} triggered signature '{title}' across {event_count} correlated event(s). "
            "Inspection blocked malicious indicators at the reverse proxy edge."
        )
        mitigation = "Review correlated telemetry JSON and approve IP containment if unauthorized."
        recommended_action = "block_ip"
        confidence = 0.89

    sample_urls = []
    for ev in related_events[:5]:
        meta = json.loads(ev["metadata_json"])
        url = meta.get("http", {}).get("url")
        if url and url not in sample_urls:
            sample_urls.append(url)

    return {
        "engine": "ai-ngfw-defense-copilot-v1",
        "analyzed_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "attacker_profile": attacker_type,
        "confidence": confidence,
        "mitre_techniques": mitre,
        "summary": summary,
        "observed_targets": sample_urls,
        "recommended_action": recommended_action,
        "mitigation_guidance": mitigation,
    }


async def analyze_incident(incident_key: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        inc_row = conn.execute(
            "SELECT * FROM security_incidents WHERE incident_key = ?",
            (incident_key,),
        ).fetchone()
        if not inc_row:
            return None
        incident = dict(inc_row)
        events = [
            dict(r)
            for r in conn.execute(
                """
                SELECT * FROM telemetry_events
                WHERE src_ip = ?
                ORDER BY occurred_at DESC
                LIMIT 10
                """,
                (incident["src_ip"],),
            ).fetchall()
        ]

    analysis = _deterministic_ai_analysis(incident, events)

    # Optional live LLM enrichment if OPENAI_API_KEY is configured
    if settings.openai_api_key:
        try:
            prompt = (
                "You are an AI-NGFW Tier-3 SOC Analyst defending against AI-powered attackers. "
                f"Incident: {incident['title']} (severity={incident['severity']}, src_ip={incident['src_ip']}, "
                f"events={incident['event_count']}). Observed URLs: {analysis['observed_targets']}. "
                "Provide a concise 2-sentence threat assessment and concrete WAF mitigation."
            )
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.post(
                    f"{settings.openai_base_url.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                    json={
                        "model": settings.openai_model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.2,
                    },
                )
                if resp.status_code == 200:
                    data = resp.json()
                    content = data["choices"][0]["message"]["content"].strip()
                    analysis["summary"] = content
                    analysis["engine"] = f"llm:{settings.openai_model}"
        except Exception:
            pass

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE security_incidents
            SET ai_status = 'Analyzed', ai_analysis_json = ?
            WHERE incident_key = ?
            """,
            (json_dumps(analysis), incident_key),
        )
        # Create a pending guardrail approval if none exists for this incident
        approval_id = f"pol_{incident_key[4:]}"
        conn.execute(
            """
            INSERT OR IGNORE INTO policies_approvals (
                id, kind, title, description, target, proposed_action,
                status, requested_by, created_at
            ) VALUES (?, 'ai_containment', ?, ?, ?, ?, 'pending', 'AI Defense Copilot', ?)
            """,
            (
                approval_id,
                f"Contain {incident['src_ip']} ({analysis['attacker_profile']})",
                analysis["mitigation_guidance"],
                incident["src_ip"],
                analysis["recommended_action"],
                now_iso,
            ),
        )

    return analysis
