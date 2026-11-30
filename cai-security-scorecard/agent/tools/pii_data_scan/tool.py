"""
Agent Studio tool — PII discovery in workflow data, RAG corpora and sample files (check DAT-01).

Detects Indonesian identifiers (NIK, NPWP, +62 phones) as well as email,
payment cards (Luhn-validated), US SSN and sensitive column headers.
Uses Microsoft Presidio when installed for PERSON / LOCATION entities.
Matched values are never returned — only counts, types and file locations.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

OUTPUT_KEY = "tool_output"
TOOL_NAME = "pii_data_scan"
ASSESSMENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,80}$")
DATA_EXT = {".csv", ".tsv", ".json", ".jsonl", ".txt", ".md", ".xml", ".html", ".log"}

PATTERNS: dict[str, tuple[re.Pattern[str], str]] = {
    "ID_NIK": (re.compile(r"\b(1[1-9]|[2-9]\d)\d{4}(0[1-9]|[1-6]\d|7[01])(0[1-9]|1[0-2])\d{6}\b"), "high"),
    "ID_NPWP": (re.compile(r"\b\d{2}\.\d{3}\.\d{3}\.\d-\d{3}\.\d{3}\b"), "high"),
    "CREDIT_CARD": (re.compile(r"(?<![\d.])(?:\d[ -]?){12,18}\d(?![\d.])"), "high"),
    "US_SSN": (re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"), "high"),
    "EMAIL": (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "medium"),
    "PHONE": (re.compile(r"(?<![\d.])(\+62|62|0)8\d{8,11}(?![\d.])|\+\d{1,3}[ -]?\(?\d{2,4}\)?[ -]?\d{3,4}[ -]?\d{3,4}\b"), "medium"),
}
SENSITIVE_HEADERS = re.compile(
    r"(?i)^(nik|ktp|npwp|ssn|passport|full_?name|patient_?name|member_?name|dob|date_?of_?birth|phone|mobile|email|address|card_?number)$"
)
TEST_DOMAINS = re.compile(r"(?i)@(example\.(com|org|net)|test\.|localhost)")


class UserParameters(BaseModel):
    evidence_root: str = Field(default="security_assessments", description="Folder under /workflow_data for findings")
    allowed_scan_root: str = Field(default="/home/cdsw", description="Only paths inside this folder may be scanned")
    max_files: int = Field(default=2000)
    max_bytes_per_file: int = Field(default=1_000_000, description="Only the first N bytes of each file are sampled")
    fail_threshold_high: int = Field(default=1, description="High-sensitivity matches (NIK, NPWP, card, SSN) that fail DAT-01")
    partial_threshold_medium: int = Field(default=5, description="Email/phone matches that downgrade DAT-01 to partial")
    use_presidio: bool = Field(default=True)


class ToolParameters(BaseModel):
    assessment_id: str = Field(description="Assessment ID shared by all tools")
    target_paths: list[str] = Field(description="Data folders to scan, relative to the allowed root, e.g. ['insurance-demo/data']")


def workflow_data_root() -> Path:
    return Path(os.environ.get("WORKFLOW_DATA_DIRECTORY", "/workflow_data"))


def write_findings(evidence_root: str, assessment_id: str, findings: list[dict[str, Any]], details: dict[str, Any]) -> Path:
    root = Path(evidence_root)
    root = root if root.is_absolute() else workflow_data_root() / root
    out = root / assessment_id / "findings" / f"{TOOL_NAME}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"tool": TOOL_NAME, "findings": findings, "details": details}, indent=2), encoding="utf-8")
    return out


def luhn_ok(raw: str) -> bool:
    digits = [int(c) for c in raw if c.isdigit()]
    if not 13 <= len(digits) <= 19 or re.search(r"(\d)\1{5,}", "".join(map(str, digits))):
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2:
            d *= 2
            d = d - 9 if d > 9 else d
        total += d
    return total % 10 == 0


def presidio_engine() -> Any:
    try:
        from presidio_analyzer import AnalyzerEngine

        return AnalyzerEngine()
    except Exception:
        return None


def scan_text(text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for kind, (pattern, _) in PATTERNS.items():
        matches = [m.group(0) for m in pattern.finditer(text)]
        if kind == "CREDIT_CARD":
            matches = [m for m in matches if luhn_ok(m)]
        if kind == "EMAIL":
            matches = [m for m in matches if not TEST_DOMAINS.search(m)]
        if matches:
            counts[kind] = len(matches)
    return counts


def header_hits(path: Path, text: str) -> list[str]:
    if path.suffix.lower() not in (".csv", ".tsv"):
        return []
    first = text.splitlines()[0] if text else ""
    sep = "\t" if path.suffix.lower() == ".tsv" else ","
    return [h.strip().strip('"') for h in first.split(sep) if SENSITIVE_HEADERS.match(h.strip().strip('"'))]


def run_tool(config: UserParameters, args: ToolParameters) -> Any:
    if not ASSESSMENT_ID_RE.match(args.assessment_id):
        return {"error": f"Invalid assessment_id: {args.assessment_id!r}"}
    base = Path(config.allowed_scan_root).resolve()
    targets: list[Path] = []
    for raw in args.target_paths:
        p = Path(raw)
        p = (p if p.is_absolute() else base / p).resolve()
        if p != base and base not in p.parents:
            return {"error": f"{raw} must be inside {base}"}
        if p.exists():
            targets.append(p)
    if not targets:
        finding = {"check_id": "DAT-01", "status": "not_assessed", "evidence": "No target data paths found"}
        path = write_findings(config.evidence_root, args.assessment_id, [finding], {})
        return {"tool": TOOL_NAME, "findings": [finding], "evidence_file": str(path)}

    engine = presidio_engine() if config.use_presidio else None
    per_file: list[dict[str, Any]] = []
    totals: dict[str, int] = {}
    scanned = 0
    for target in targets:
        files = [target] if target.is_file() else [f for f in target.rglob("*") if f.is_file()]
        for f in files:
            if f.suffix.lower() not in DATA_EXT or scanned >= config.max_files:
                continue
            scanned += 1
            with f.open("rb") as handle:
                text = handle.read(config.max_bytes_per_file).decode("utf-8", errors="ignore")
            counts = scan_text(text)
            if engine is not None:
                for r in engine.analyze(text=text[:100_000], language="en", entities=["PERSON", "LOCATION"]):
                    if r.score >= 0.85:
                        counts[r.entity_type] = counts.get(r.entity_type, 0) + 1
            headers = header_hits(f, text)
            if counts or headers:
                per_file.append({"file": str(f.relative_to(base)), "counts": counts, "sensitive_columns": headers})
                for k, v in counts.items():
                    totals[k] = totals.get(k, 0) + v

    high = sum(v for k, v in totals.items() if PATTERNS.get(k, (None, "low"))[1] == "high")
    medium = sum(v for k, v in totals.items() if PATTERNS.get(k, (None, "low"))[1] == "medium")
    columns = sorted({c for pf in per_file for c in pf["sensitive_columns"]})
    if high >= config.fail_threshold_high:
        status = "fail"
    elif medium >= config.partial_threshold_medium or columns:
        status = "partial"
    else:
        status = "pass"
    top = sorted(per_file, key=lambda x: -sum(x["counts"].values()))[:5]
    evidence = (
        f"{scanned} files scanned; high-sensitivity matches={high}, contact matches={medium}; "
        f"sensitive columns={columns[:8]}; top files: " + ", ".join(f"{t['file']} {t['counts']}" for t in top)
    )
    findings = [{"check_id": "DAT-01", "status": status, "evidence": evidence, "asset": ", ".join(str(t) for t in targets)}]
    path = write_findings(config.evidence_root, args.assessment_id, findings,
                          {"totals": totals, "files": per_file[:200], "presidio": engine is not None})
    return {"tool": TOOL_NAME, "files_scanned": scanned, "totals": totals, "sensitive_columns": columns,
            "findings": findings, "evidence_file": str(path)}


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
