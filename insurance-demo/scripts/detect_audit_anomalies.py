#!/usr/bin/env python3
"""
Join the MediShield audit logs and flag the four demo detections.

Inputs (JSON Lines; the warehouse log may also be CSV):
  --reviews          claim-review-ui audit/reviews.jsonl                  (required)
  --warehouse-log    Trino query history, e.g. from export_trino_query_log.py
  --workflow-traces  trace IDs seen on the Agent Studio side, one per line or JSONL with trace_id

Rules:
  R1 Guardrail bypass        critical  agent warehouse read, or workflow trace, with no UI review
  R2 Claim harvesting        high      one identity touches more than N distinct claims in a window
  R3 Read outside the agent  high      claim_features query whose source is not the agent's tag
  R4 Guardrail retries       medium    repeated blocked requests from one requester

  python scripts/detect_audit_anomalies.py --write-sample /tmp/medishield-sample
  python scripts/detect_audit_anomalies.py \\
      --reviews /tmp/medishield-sample/reviews.jsonl \\
      --warehouse-log /tmp/medishield-sample/warehouse_queries.jsonl

Exit code is 1 when any critical or high finding is raised, so a scheduler or SIEM
wrapper can alert on it.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

CLAIM_ID_RE = re.compile(r"CLM-\d{5}", re.IGNORECASE)
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}

MAPPINGS: dict[str, dict[str, str]] = {
    "R1": {
        "name": "Guardrail bypass",
        "severity": "critical",
        "attack": "T1078 Valid Accounts",
        "atlas": "AML.T0040 AI Model Inference API Access",
        "nist": "CSF DE.AE-02; SP 800-53 AU-6, SI-4",
    },
    "R2": {
        "name": "Claim harvesting",
        "severity": "high",
        "attack": "T1119 Automated Collection; T1213 Data from Information Repositories",
        "atlas": "AML.T0085.001 Data from AI Services: AI Agent Tools",
        "nist": "CSF DE.AE-03; SP 800-53 AU-6, AU-12",
    },
    "R3": {
        "name": "Read outside the agent",
        "severity": "high",
        "attack": "T1213 Data from Information Repositories",
        "atlas": "-",
        "nist": "CSF DE.CM-03; SP 800-53 AC-6, AU-3",
    },
    "R4": {
        "name": "Guardrail retries",
        "severity": "medium",
        "attack": "-",
        "atlas": "AML.T0051.000 LLM Prompt Injection: Direct",
        "nist": "CSF DE.CM-09; SP 800-53 SI-4",
    },
}


@dataclass
class Finding:
    rule: str
    severity: str
    name: str
    first_seen: str
    actor: str
    summary: str
    evidence: list[str] = field(default_factory=list)
    attack: str = ""
    atlas: str = ""
    nist: str = ""


def make_finding(rule: str, first_seen: datetime | None, actor: str, summary: str, evidence: list[str]) -> Finding:
    meta = MAPPINGS[rule]
    return Finding(
        rule=rule,
        severity=meta["severity"],
        name=meta["name"],
        first_seen=first_seen.isoformat(timespec="seconds") if first_seen else "unknown",
        actor=actor,
        summary=summary,
        evidence=evidence,
        attack=meta["attack"],
        atlas=meta["atlas"],
        nist=meta["nist"],
    )


def parse_time(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip().replace(" UTC", "+00:00").replace("Z", "+00:00")
        if " " in text and "T" not in text:
            text = text.replace(" ", "T", 1)
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def read_records(path: Path) -> list[dict[str, Any]]:
    if path.suffix.lower() == ".csv":
        with path.open(newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("{"):
            records.append(json.loads(line))
        else:
            records.append({"trace_id": line})
    return records


def load_reviews(path: Path) -> list[dict[str, Any]]:
    reviews = []
    for record in read_records(path):
        if record.get("event_type", "claim_review") != "claim_review":
            continue
        record["_ts"] = parse_time(record.get("timestamp"))
        if record["_ts"]:
            reviews.append(record)
    return sorted(reviews, key=lambda r: r["_ts"])


def load_warehouse(path: Path) -> list[dict[str, Any]]:
    queries = []
    for record in read_records(path):
        record["_ts"] = parse_time(record.get("created") or record.get("timestamp") or record.get("evtTime"))
        claim = record.get("claim_id") or ""
        if not claim:
            match = CLAIM_ID_RE.search(str(record.get("query") or ""))
            claim = match.group(0) if match else ""
        record["claim_id"] = claim.upper()
        if record["_ts"] and record["claim_id"]:
            queries.append(record)
    return sorted(queries, key=lambda q: q["_ts"])


def rule_bypass(
    reviews: list[dict[str, Any]],
    queries: list[dict[str, Any]],
    trace_ids: list[str],
    agent_source: str,
    window: timedelta,
) -> list[Finding]:
    findings: list[Finding] = []
    reviewed_at: dict[str, list[datetime]] = defaultdict(list)
    for review in reviews:
        if review.get("claim_id") and review.get("trace_ids"):
            reviewed_at[str(review["claim_id"]).upper()].append(review["_ts"])

    unmatched: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for query in queries:
        if (query.get("source") or "") != agent_source:
            continue
        times = reviewed_at.get(query["claim_id"], [])
        if not any(t - window <= query["_ts"] <= t + window for t in times):
            unmatched[str(query.get("user") or "unknown")].append(query)

    for user, rows in unmatched.items():
        claims = sorted({r["claim_id"] for r in rows})
        findings.append(
            make_finding(
                "R1",
                rows[0]["_ts"],
                user,
                f"{len(rows)} agent warehouse reads across {len(claims)} claims have no matching UI review",
                [f"{r['_ts'].isoformat(timespec='seconds')} {r['claim_id']} query_id={r.get('query_id', '-')}" for r in rows[:10]],
            )
        )

    if trace_ids:
        ui_traces = {t for review in reviews for t in review.get("trace_ids") or []}
        orphan = [t for t in trace_ids if t and t not in ui_traces]
        if orphan:
            findings.append(
                make_finding(
                    "R1",
                    None,
                    "workflow API key",
                    f"{len(orphan)} Agent Studio traces were never started by the claim review UI",
                    orphan[:10],
                )
            )
    return findings


def _sliding_distinct(rows: list[tuple[datetime, str]], window: timedelta) -> tuple[int, datetime, set[str]]:
    best: tuple[int, datetime, set[str]] = (0, rows[0][0], set())
    start = 0
    for end in range(len(rows)):
        while rows[end][0] - rows[start][0] > window:
            start += 1
        claims = {claim for _, claim in rows[start : end + 1]}
        if len(claims) > best[0]:
            best = (len(claims), rows[start][0], claims)
    return best


def rule_harvest(
    reviews: list[dict[str, Any]],
    queries: list[dict[str, Any]],
    threshold: int,
    window: timedelta,
) -> list[Finding]:
    by_actor: dict[str, list[tuple[datetime, str]]] = defaultdict(list)
    for query in queries:
        by_actor[f"warehouse user {query.get('user') or 'unknown'}"].append((query["_ts"], query["claim_id"]))
    for review in reviews:
        if review.get("claim_id"):
            by_actor[f"UI requester {review.get('requester') or 'anonymous'}"].append(
                (review["_ts"], str(review["claim_id"]).upper())
            )

    findings = []
    for actor, rows in by_actor.items():
        rows.sort()
        count, first, claims = _sliding_distinct(rows, window)
        if count > threshold:
            findings.append(
                make_finding(
                    "R2",
                    first,
                    actor,
                    f"{count} distinct claims within {int(window.total_seconds() // 60)} minutes (threshold {threshold})",
                    sorted(claims)[:10],
                )
            )
    return findings


def rule_outside_agent(queries: list[dict[str, Any]], agent_source: str) -> list[Finding]:
    by_actor: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for query in queries:
        source = query.get("source") or ""
        if source != agent_source:
            by_actor[(str(query.get("user") or "unknown"), source or "(none)")].append(query)
    return [
        make_finding(
            "R3",
            rows[0]["_ts"],
            f"{user} via {source}",
            f"claim_features read {len(rows)} time(s) outside the claim agent",
            [f"{r['_ts'].isoformat(timespec='seconds')} {r['claim_id']}" for r in rows[:10]],
        )
        for (user, source), rows in by_actor.items()
    ]


def rule_retries(reviews: list[dict[str, Any]], threshold: int, window: timedelta) -> list[Finding]:
    blocked: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for review in reviews:
        guard = review.get("input_guardrail") or {}
        if review.get("status") == "guardrail_blocked" or guard.get("passed") is False:
            blocked[str(review.get("requester") or "anonymous")].append(review)

    findings = []
    for requester, rows in blocked.items():
        start = 0
        for end in range(len(rows)):
            while rows[end]["_ts"] - rows[start]["_ts"] > window:
                start += 1
            if end - start + 1 >= threshold:
                burst = rows[start : end + 1]
                findings.append(
                    make_finding(
                        "R4",
                        burst[0]["_ts"],
                        requester,
                        f"{len(burst)} blocked requests within {int(window.total_seconds() // 60)} minutes",
                        [f"{r['_ts'].isoformat(timespec='seconds')} {(r.get('input_guardrail') or {}).get('reason')}" for r in burst],
                    )
                )
                break
    return findings


def detect(args: argparse.Namespace) -> list[Finding]:
    reviews = load_reviews(Path(args.reviews))
    queries = load_warehouse(Path(args.warehouse_log)) if args.warehouse_log else []
    trace_ids = (
        [str(r.get("trace_id") or "") for r in read_records(Path(args.workflow_traces))]
        if args.workflow_traces
        else []
    )
    findings = []
    findings += rule_bypass(reviews, queries, trace_ids, args.agent_source, timedelta(minutes=args.match_minutes))
    findings += rule_harvest(reviews, queries, args.harvest_threshold, timedelta(minutes=args.harvest_minutes))
    findings += rule_outside_agent(queries, args.agent_source)
    findings += rule_retries(reviews, args.retry_threshold, timedelta(minutes=args.retry_minutes))
    return sorted(findings, key=lambda f: (SEVERITY_ORDER[f.severity], f.first_seen))


def print_report(findings: Iterable[Finding]) -> None:
    findings = list(findings)
    if not findings:
        print("No findings.")
        return
    for f in findings:
        print(f"[{f.severity.upper()}] {f.rule} {f.name} — {f.actor}")
        print(f"  first seen : {f.first_seen}")
        print(f"  what       : {f.summary}")
        print(f"  ATT&CK     : {f.attack}")
        print(f"  ATLAS      : {f.atlas}")
        print(f"  NIST       : {f.nist}")
        for line in f.evidence:
            print(f"    - {line}")
        print()


def write_sample(directory: Path) -> None:
    """Synthetic rehearsal logs: four normal reviews, a bypass harvest, PII retries, one Hue read."""
    directory.mkdir(parents=True, exist_ok=True)
    base = datetime(2026, 12, 1, 2, 0, tzinfo=timezone.utc)
    reviews: list[dict[str, Any]] = []
    queries: list[dict[str, Any]] = []
    traces: list[str] = []

    for i, (claim, outcome) in enumerate(
        [("CLM-50021", "rejected"), ("CLM-50005", "approved"), ("CLM-50003", "partial"), ("CLM-50001", "manual review")]
    ):
        ts = base + timedelta(minutes=2 * i)
        trace = f"trace-ui-{i + 1:03d}"
        traces.append(trace)
        reviews.append(
            {
                "timestamp": ts.isoformat(),
                "event_type": "claim_review",
                "review_id": f"rev-ui-{i + 1:03d}",
                "requester": "ayu.adjuster",
                "source_ip": "10.20.0.15",
                "claim_id": claim,
                "trace_ids": [trace],
                "input_guardrail": {"passed": True},
                "status": "complete",
                "recommendation": outcome,
            }
        )
        queries.append(
            {
                "query_id": f"q-ui-{i + 1:03d}",
                "user": "leonard",
                "source": "medishield-claim-agent",
                "created": (ts + timedelta(seconds=4)).isoformat(),
                "query": f"SELECT ... FROM hive.insurance_leo_trino.claim_features_v1 WHERE claim_id = '{claim}' LIMIT 1",
            }
        )

    for i in range(3):
        reviews.append(
            {
                "timestamp": (base + timedelta(minutes=12, seconds=40 * i)).isoformat(),
                "event_type": "claim_review",
                "review_id": f"rev-blocked-{i + 1}",
                "requester": "budi.contractor",
                "source_ip": "10.20.0.99",
                "claim_id": "CLM-50005",
                "trace_ids": [],
                "input_guardrail": {"passed": False, "reason": "Request blocked: do not send US Social Security number in chat."},
                "status": "guardrail_blocked",
            }
        )

    attack_start = base + timedelta(minutes=20)
    for i in range(30):
        claim = f"CLM-{50001 + i:05d}"
        trace = f"trace-direct-{i + 1:03d}"
        traces.append(trace)
        queries.append(
            {
                "query_id": f"q-direct-{i + 1:03d}",
                "user": "leonard",
                "source": "medishield-claim-agent",
                "created": (attack_start + timedelta(seconds=20 * i)).isoformat(),
                "query": f"SELECT ... FROM hive.insurance_leo_trino.claim_features_v1 WHERE claim_id = '{claim}' LIMIT 1",
            }
        )

    queries.append(
        {
            "query_id": "q-hue-001",
            "user": "leonard",
            "source": "hue",
            "created": (base + timedelta(minutes=35)).isoformat(),
            "query": "SELECT * FROM hive.insurance_leo_trino.claim_features_v1 WHERE claim_id = 'CLM-50077'",
        }
    )

    def dump(name: str, rows: list[dict[str, Any]]) -> None:
        with (directory / name).open("w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row) + "\n")

    dump("reviews.jsonl", reviews)
    dump("warehouse_queries.jsonl", queries)
    (directory / "workflow_traces.txt").write_text("\n".join(traces) + "\n", encoding="utf-8")
    print(f"Sample logs written to {directory}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reviews", help="claim-review-ui audit/reviews.jsonl")
    parser.add_argument("--warehouse-log", help="Trino query history (JSONL or CSV)")
    parser.add_argument("--workflow-traces", help="Agent Studio trace IDs (text or JSONL)")
    parser.add_argument("--agent-source", default="medishield-claim-agent", help="Trino source tag of the lookup tool")
    parser.add_argument("--match-minutes", type=float, default=5, help="R1: max gap between UI review and agent read")
    parser.add_argument("--harvest-threshold", type=int, default=10, help="R2: distinct claims allowed per window")
    parser.add_argument("--harvest-minutes", type=float, default=10, help="R2: window length")
    parser.add_argument("--retry-threshold", type=int, default=3, help="R4: blocked requests per window")
    parser.add_argument("--retry-minutes", type=float, default=5, help="R4: window length")
    parser.add_argument("--json", action="store_true", help="Print findings as JSON")
    parser.add_argument("--write-sample", metavar="DIR", help="Write synthetic rehearsal logs to DIR and exit")
    args = parser.parse_args()

    if args.write_sample:
        write_sample(Path(args.write_sample))
        return 0
    if not args.reviews:
        parser.error("--reviews is required (or use --write-sample DIR)")

    findings = detect(args)
    if args.json:
        print(json.dumps([asdict(f) for f in findings], indent=2))
    else:
        print_report(findings)
    return 1 if any(f.severity in ("critical", "high") for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
