"""
Agent Studio tool — compute the CAI AI-workflow security score.

Deterministic: the score is calculated here from evidence files written by the
scanner tools, never by the LLM. Same evidence in, same score out.

Evidence layout (under /workflow_data):
    security_assessments/<assessment_id>/findings/<tool_name>.json
    security_assessments/<assessment_id>/scorecard.json   (written here)
    security_assessments/<assessment_id>/scorecard.md     (written here)
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

OUTPUT_KEY = "tool_output"
ASSESSMENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,80}$")
STATUS_RANK = {"fail": 0, "error": 1, "partial": 2, "pass": 3, "not_assessed": 4, "not_applicable": 5}
SCORED_STATUSES = {"pass", "partial", "fail"}


class UserParameters(BaseModel):
    evidence_root: str = Field(
        default="security_assessments",
        description="Folder under /workflow_data where scanner tools write findings",
    )
    catalog_path: str = Field(
        default="",
        description="Optional path to checks_catalog.json. Empty = file next to this tool.",
    )
    strict_mode: bool = Field(
        default=False,
        description="If true, checks that were not assessed count as fail instead of lowering coverage",
    )


class ToolParameters(BaseModel):
    assessment_id: str = Field(description="Assessment ID shared by all scanner tools, e.g. claims-app-20261201")
    application_name: str = Field(description="Name of the customer AI workflow application being assessed")
    attested_findings_json: str = Field(
        default="",
        description=(
            "Optional JSON list of findings for attestation-only checks, e.g. "
            '[{"check_id":"OPS-04","status":"pass","evidence":"Use case register RISK-12"}]'
        ),
    )


def workflow_data_root() -> Path:
    return Path(os.environ.get("WORKFLOW_DATA_DIRECTORY", "/workflow_data"))


def tool_dir() -> Path:
    try:
        return Path(__file__).resolve().parent
    except NameError:
        return Path("/tool")


def resolve(path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else workflow_data_root() / p


def load_catalog(config: UserParameters) -> dict[str, Any]:
    path = resolve(config.catalog_path) if config.catalog_path else tool_dir() / "checks_catalog.json"
    return json.loads(path.read_text(encoding="utf-8"))


def load_tool_findings(findings_dir: Path) -> tuple[list[dict[str, Any]], list[str]]:
    findings: list[dict[str, Any]] = []
    sources: list[str] = []
    if not findings_dir.is_dir():
        return findings, sources
    for file in sorted(findings_dir.glob("*.json")):
        payload = json.loads(file.read_text(encoding="utf-8"))
        tool = payload.get("tool", file.stem)
        sources.append(tool)
        for finding in payload.get("findings", []):
            finding.setdefault("source", tool)
            findings.append(finding)
    return findings, sources


def parse_attested(raw: str, checks: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    if not raw.strip():
        return [], []
    warnings: list[str] = []
    try:
        items = json.loads(raw)
    except json.JSONDecodeError as exc:
        return [], [f"attested_findings_json is not valid JSON: {exc}"]
    accepted: list[dict[str, Any]] = []
    for item in items if isinstance(items, list) else []:
        check = checks.get(str(item.get("check_id", "")).upper())
        if not check:
            warnings.append(f"Unknown check_id ignored: {item.get('check_id')}")
            continue
        if check["method"] != "attestation":
            warnings.append(f"{check['id']} must be assessed by {check['tool']}; attestation ignored")
            continue
        status = str(item.get("status", "")).lower()
        evidence = str(item.get("evidence", "")).strip()
        if status in ("pass", "partial") and not evidence:
            status = "not_assessed"
            warnings.append(f"{check['id']} attested without evidence; treated as not_assessed")
        accepted.append({"check_id": check["id"], "status": status, "evidence": evidence, "source": "attested"})
    return accepted, warnings


def merge_findings(findings: list[dict[str, Any]], checks: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Worst status per check wins; tool evidence takes precedence over attestation."""
    merged: dict[str, dict[str, Any]] = {}
    for f in findings:
        check_id = str(f.get("check_id", "")).upper()
        if check_id not in checks:
            continue
        status = str(f.get("status", "not_assessed")).lower()
        if status not in STATUS_RANK:
            status = "error"
        kind = "attested" if f.get("source") == "attested" else "tool"
        entry = merged.get(check_id)
        if entry and entry["source_kind"] == "tool" and kind == "attested":
            continue
        if entry is None or (entry["source_kind"] == "attested" and kind == "tool"):
            entry = {"status": status, "evidence": [], "assets": [], "source_kind": kind, "sources": []}
            merged[check_id] = entry
        elif STATUS_RANK[status] < STATUS_RANK[entry["status"]]:
            entry["status"] = status
        if f.get("source") and f["source"] not in entry["sources"]:
            entry["sources"].append(str(f["source"]))
        if f.get("evidence"):
            entry["evidence"].append(str(f["evidence"])[:500])
        if f.get("asset"):
            entry["assets"].append(str(f["asset"]))
    return merged


def grade_for(score: float, bands: list[dict[str, Any]]) -> dict[str, Any]:
    for band in bands:
        if score >= band["min"]:
            return band
    return bands[-1]


def apply_caps(score: float, results: dict[str, dict[str, Any]], catalog: dict[str, Any]) -> tuple[float, list[dict[str, Any]]]:
    critical_fails = [
        cid for cid, r in results.items() if r["severity"] == "critical" and r["status"] == "fail"
    ]
    applied: list[dict[str, Any]] = []
    for cap in catalog.get("caps", []):
        triggered = False
        if "when_all_fail" in cap:
            triggered = all(
                any(results.get(cid, {}).get("status") == "fail" for cid in group)
                for group in cap["when_all_fail"]
            )
        elif "min_critical_fails" in cap:
            triggered = len(critical_fails) >= cap["min_critical_fails"]
        if triggered and score > cap["max_score"]:
            applied.append({"id": cap["id"], "description": cap["description"], "max_score": cap["max_score"]})
            score = float(cap["max_score"])
    return score, applied


def previous_scorecard(root: Path, application_name: str, current_id: str) -> dict[str, Any] | None:
    best: dict[str, Any] | None = None
    if not root.is_dir():
        return None
    for path in root.glob("*/scorecard.json"):
        if path.parent.name == current_id:
            continue
        try:
            card = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if card.get("application_name") != application_name:
            continue
        if best is None or card.get("generated_at", "") > best.get("generated_at", ""):
            best = card
    return best


def score(catalog: dict[str, Any], merged: dict[str, dict[str, Any]], strict: bool) -> dict[str, Any]:
    sev_w = catalog["severity_weights"]
    factors = catalog["status_factors"]
    results: dict[str, dict[str, Any]] = {}
    domain_acc: dict[str, dict[str, float]] = {
        d: {"earned": 0.0, "possible": 0.0, "assessed": 0, "total": 0} for d in catalog["domains"]
    }

    for check in catalog["checks"]:
        found = merged.get(check["id"])
        status = found["status"] if found else "not_assessed"
        effective = "fail" if strict and status in ("not_assessed", "error") else status
        if effective == "error":
            effective = "not_assessed"
        acc = domain_acc[check["domain"]]
        if status != "not_applicable":
            acc["total"] += 1
        if effective in SCORED_STATUSES:
            weight = sev_w[check["severity"]]
            acc["possible"] += weight
            acc["earned"] += weight * factors[effective]
            acc["assessed"] += 1
        results[check["id"]] = {
            "id": check["id"],
            "domain": check["domain"],
            "title": check["title"],
            "severity": check["severity"],
            "status": effective,
            "raw_status": status,
            "source": ", ".join(found["sources"]) if found else None,
            "evidence": (found or {}).get("evidence", [])[:5],
            "assets": sorted(set((found or {}).get("assets", [])))[:10],
            "frameworks": check["frameworks"],
            "remediation": check["remediation"],
        }

    domains: dict[str, dict[str, Any]] = {}
    weighted_sum = 0.0
    weight_total = 0.0
    assessed_total = 0
    applicable_total = 0
    for code, meta in catalog["domains"].items():
        acc = domain_acc[code]
        assessed_total += acc["assessed"]
        applicable_total += acc["total"]
        domain_score = round(100 * acc["earned"] / acc["possible"], 1) if acc["possible"] else None
        domains[code] = {
            "name": meta["name"],
            "weight": meta["weight"],
            "score": domain_score,
            "checks_assessed": acc["assessed"],
            "checks_total": acc["total"],
        }
        if domain_score is not None:
            weighted_sum += domain_score * meta["weight"]
            weight_total += meta["weight"]

    raw_score = round(weighted_sum / weight_total, 1) if weight_total else 0.0
    final_score, caps = apply_caps(raw_score, results, catalog)
    coverage = round(assessed_total / applicable_total, 3) if applicable_total else 0.0
    return {
        "results": results,
        "domains": domains,
        "raw_score": raw_score,
        "final_score": round(final_score, 1),
        "caps_applied": caps,
        "coverage": coverage,
    }


def top_risks(results: dict[str, dict[str, Any]], catalog: dict[str, Any], limit: int = 10) -> list[dict[str, Any]]:
    sev_w = catalog["severity_weights"]
    risky = [r for r in results.values() if r["status"] in ("fail", "partial")]
    risky.sort(
        key=lambda r: (
            sev_w[r["severity"]] * catalog["domains"][r["domain"]]["weight"] * (1.0 if r["status"] == "fail" else 0.5)
        ),
        reverse=True,
    )
    return [
        {
            "check_id": r["id"],
            "severity": r["severity"],
            "status": r["status"],
            "title": r["title"],
            "evidence": r["evidence"][:2],
            "remediation": r["remediation"],
        }
        for r in risky[:limit]
    ]


def framework_rollup(results: dict[str, dict[str, Any]]) -> dict[str, dict[str, int]]:
    rollup: dict[str, dict[str, int]] = {}
    for r in results.values():
        for fw in r["frameworks"]:
            bucket = rollup.setdefault(fw, {"pass": 0, "partial": 0, "fail": 0, "not_assessed": 0})
            key = r["status"] if r["status"] in bucket else "not_assessed"
            bucket[key] += 1
    return dict(sorted(rollup.items()))


def render_markdown(card: dict[str, Any]) -> str:
    lines = [
        f"# AI Workflow Security Scorecard — {card['application_name']}",
        "",
        f"- Assessment ID: `{card['assessment_id']}`",
        f"- Generated: {card['generated_at']}",
        f"- **Score: {card['score']} / 100 — Grade {card['grade']} ({card['rating']})**"
        + (" — PROVISIONAL (low coverage)" if card["provisional"] else ""),
        f"- Raw score before caps: {card['raw_score']}",
        f"- Coverage: {round(card['coverage'] * 100)}% of checks assessed",
    ]
    if card.get("previous"):
        prev = card["previous"]
        lines.append(f"- Previous: {prev['score']} ({prev['assessment_id']}) — change {card['delta']:+.1f}")
    if card["caps_applied"]:
        lines += ["", "## Score caps applied", ""]
        lines += [f"- **{c['id']}** — {c['description']} (max {c['max_score']})" for c in card["caps_applied"]]
    lines += ["", "## Domain scores", "", "| Domain | Weight | Score | Assessed |", "|---|---|---|---|"]
    for code, d in card["domains"].items():
        shown = "n/a" if d["score"] is None else d["score"]
        lines.append(f"| {code} — {d['name']} | {d['weight']} | {shown} | {d['checks_assessed']}/{d['checks_total']} |")
    lines += ["", "## Top risks", ""]
    for i, risk in enumerate(card["top_risks"], 1):
        lines.append(f"{i}. **{risk['check_id']}** [{risk['severity']}/{risk['status']}] {risk['title']}")
        for ev in risk["evidence"]:
            lines.append(f"   - Evidence: {ev}")
        lines.append(f"   - Fix: {risk['remediation']}")
    lines += ["", "## All checks", "", "| Check | Severity | Status | Source | Title |", "|---|---|---|---|---|"]
    for r in card["checks"]:
        lines.append(f"| {r['id']} | {r['severity']} | {r['status']} | {r['source'] or '-'} | {r['title']} |")
    if card["warnings"]:
        lines += ["", "## Warnings", ""] + [f"- {w}" for w in card["warnings"]]
    return "\n".join(lines) + "\n"


def run_tool(config: UserParameters, args: ToolParameters) -> Any:
    if not ASSESSMENT_ID_RE.match(args.assessment_id):
        return {"error": f"Invalid assessment_id: {args.assessment_id!r}"}

    catalog = load_catalog(config)
    checks = {c["id"]: c for c in catalog["checks"]}
    root = resolve(config.evidence_root)
    assessment_dir = root / args.assessment_id

    tool_findings, sources = load_tool_findings(assessment_dir / "findings")
    attested, warnings = parse_attested(args.attested_findings_json, checks)
    merged = merge_findings(tool_findings + attested, checks)
    scored = score(catalog, merged, config.strict_mode)

    band = grade_for(scored["final_score"], catalog["grade_bands"])
    provisional = scored["coverage"] < catalog.get("min_coverage_for_final", 0.7)
    missing_tools = sorted({c["tool"] for c in catalog["checks"]} - set(sources) - {"governance_questionnaire"})
    if missing_tools:
        warnings.append("No evidence from: " + ", ".join(missing_tools))

    card: dict[str, Any] = {
        "assessment_id": args.assessment_id,
        "application_name": args.application_name,
        "catalog_version": catalog["catalog_version"],
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "score": scored["final_score"],
        "raw_score": scored["raw_score"],
        "grade": band["grade"],
        "rating": band["label"],
        "provisional": provisional,
        "coverage": scored["coverage"],
        "caps_applied": scored["caps_applied"],
        "domains": scored["domains"],
        "top_risks": top_risks(scored["results"], catalog),
        "framework_rollup": framework_rollup(scored["results"]),
        "evidence_sources": sources,
        "warnings": warnings,
        "checks": list(scored["results"].values()),
    }

    prev = previous_scorecard(root, args.application_name, args.assessment_id)
    if prev:
        card["previous"] = {"assessment_id": prev["assessment_id"], "score": prev["score"], "grade": prev["grade"]}
        card["delta"] = round(card["score"] - prev["score"], 1)

    assessment_dir.mkdir(parents=True, exist_ok=True)
    (assessment_dir / "scorecard.json").write_text(json.dumps(card, indent=2), encoding="utf-8")
    (assessment_dir / "scorecard.md").write_text(render_markdown(card), encoding="utf-8")

    return {
        "assessment_id": card["assessment_id"],
        "application_name": card["application_name"],
        "score": card["score"],
        "grade": card["grade"],
        "rating": card["rating"],
        "provisional": provisional,
        "coverage": card["coverage"],
        "caps_applied": card["caps_applied"],
        "domain_scores": {k: v["score"] for k, v in card["domains"].items()},
        "top_risks": card["top_risks"][:5],
        "previous": card.get("previous"),
        "delta": card.get("delta"),
        "warnings": warnings,
        "report_path": str(assessment_dir / "scorecard.md"),
        "agent_instruction": "Report score, grade, caps and top risks exactly as returned. Do not recompute.",
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--user-params", required=True)
    parser.add_argument("--tool-params", required=True)
    cli_args = parser.parse_args()

    user_config = UserParameters(**json.loads(cli_args.user_params))
    tool_args = ToolParameters(**json.loads(cli_args.tool_params))
    result = run_tool(user_config, tool_args)
    print(OUTPUT_KEY, json.dumps(result, indent=2, default=str))
