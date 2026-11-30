"""
Agent Studio tool — secrets, SAST and supply-chain scan of a CAI project folder.

Covers checks SEC-01, SEC-03, SEC-04, SCM-01, SCM-02, SCM-03, SCM-05.
Uses bandit / pip-audit / detect-secrets / modelscan when installed in the tool
venv; falls back to built-in regex and AST checks otherwise.
Secrets are always redacted before they leave this tool.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

OUTPUT_KEY = "tool_output"
TOOL_NAME = "code_supply_chain_scan"
ASSESSMENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,80}$")

SECRET_PATTERNS = {
    "aws_access_key": re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"),
    "private_key": re.compile(r"-----BEGIN (RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    "openai_key": re.compile(r"\bsk-(proj-)?[A-Za-z0-9_-]{20,}\b"),
    "github_token": re.compile(r"\b(ghp|gho|ghs|ghu)_[A-Za-z0-9]{36}\b"),
    "slack_token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    "google_api_key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    "generic_assignment": re.compile(
        r"""(?i)\b(api[_-]?key|secret|token|passw(or)?d|access[_-]?key)\b["']?\s*[:=]\s*["']([^"'\s]{12,})["']"""
    ),
}
PLACEHOLDER_RE = re.compile(r"(?i)(your|example|changeme|placeholder|xxx|<|\$\{|dummy|redacted|\*\*\*)")
CREDENTIAL_FILES = re.compile(r"(?i)(^\.env(\.(?!example|sample|template).+)?$|\.pem$|\.p12$|\.pfx$|^id_rsa|^\.netrc$|^credentials(\.json)?$|\.keytab$)")
MODEL_PICKLE_EXT = {".pkl", ".pickle", ".joblib", ".pt", ".pth", ".ckpt"}
TEXT_EXT = {".py", ".ipynb", ".json", ".yaml", ".yml", ".toml", ".cfg", ".ini", ".env", ".sh", ".txt", ".md", ".sql", ".js", ".ts"}
SECRET_NAME_RE = re.compile(r"(?i)(api_?key|token|secret|passw(or)?d|jwt|credential)")
DANGEROUS_CALLS = {
    "eval": "high", "exec": "high", "os.system": "high", "os.popen": "high",
    "pickle.loads": "high", "pickle.load": "medium", "yaml.load": "medium",
    "marshal.loads": "high", "subprocess.call": "medium", "subprocess.run": "medium",
    "subprocess.Popen": "medium", "subprocess.check_output": "medium",
}


class UserParameters(BaseModel):
    evidence_root: str = Field(default="security_assessments", description="Folder under /workflow_data for findings")
    allowed_scan_root: str = Field(
        default="/home/cdsw",
        description="Only paths inside this folder may be scanned (protects the assessor from path abuse)",
    )
    exclude_dirs: list[str] = Field(
        default=[".git", ".venv", "venv", "node_modules", "__pycache__", "site-packages", ".pylibs", ".ipynb_checkpoints"],
    )
    run_pip_audit: bool = Field(default=True, description="Query OSV via pip-audit (needs egress to pypi/osv)")
    max_files: int = Field(default=5000)
    max_file_bytes: int = Field(default=2_000_000)


class ToolParameters(BaseModel):
    assessment_id: str = Field(description="Assessment ID shared by all tools")
    target_path: str = Field(description="Project folder to scan, relative to the allowed scan root, e.g. insurance-demo")


def workflow_data_root() -> Path:
    return Path(os.environ.get("WORKFLOW_DATA_DIRECTORY", "/workflow_data"))


def write_findings(evidence_root: str, assessment_id: str, findings: list[dict[str, Any]], details: dict[str, Any]) -> Path:
    root = Path(evidence_root)
    root = root if root.is_absolute() else workflow_data_root() / root
    out = root / assessment_id / "findings" / f"{TOOL_NAME}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"tool": TOOL_NAME, "findings": findings, "details": details}, indent=2), encoding="utf-8")
    return out


def resolve_target(config: UserParameters, target: str) -> Path:
    base = Path(config.allowed_scan_root).resolve()
    candidate = Path(target)
    candidate = (candidate if candidate.is_absolute() else base / candidate).resolve()
    if candidate != base and base not in candidate.parents:
        raise ValueError(f"target_path must be inside {base}")
    if not candidate.exists():
        raise ValueError(f"target_path not found: {candidate}")
    return candidate


def iter_files(root: Path, config: UserParameters) -> list[Path]:
    files: list[Path] = []
    excluded = set(config.exclude_dirs)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in excluded]
        for name in filenames:
            files.append(Path(dirpath) / name)
            if len(files) >= config.max_files:
                return files
    return files


def redact(value: str) -> str:
    return value[:4] + "***" if len(value) > 4 else "***"


def rel(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def scan_secrets(files: list[Path], root: Path, config: UserParameters) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for path in files:
        if path.suffix.lower() not in TEXT_EXT and not path.name.startswith(".env"):
            continue
        try:
            if path.stat().st_size > config.max_file_bytes:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for kind, pattern in SECRET_PATTERNS.items():
                match = pattern.search(line)
                if not match:
                    continue
                value = match.group(match.lastindex or 0) if kind == "generic_assignment" else match.group(0)
                if PLACEHOLDER_RE.search(value) or "os.environ" in line or "getenv" in line:
                    continue
                hits.append({"file": rel(path, root), "line": lineno, "type": kind, "value": redact(value)})
    return hits


def run_detect_secrets(root: Path) -> list[dict[str, Any]] | None:
    exe = shutil.which("detect-secrets")
    if not exe:
        return None
    try:
        proc = subprocess.run([exe, "scan", "--all-files", str(root)], capture_output=True, text=True, timeout=300)
        data = json.loads(proc.stdout or "{}")
    except (subprocess.SubprocessError, json.JSONDecodeError):
        return None
    hits = []
    for file, items in data.get("results", {}).items():
        for item in items:
            # Entropy and keyword plugins flood real projects with false positives; the
            # built-in generic_assignment regex covers keyword secrets with placeholder filtering.
            if item.get("type") in ("Hex High Entropy String", "Base64 High Entropy String", "Secret Keyword"):
                continue
            hits.append({"file": rel(Path(file), root), "line": item.get("line_number"), "type": item.get("type"), "value": "***"})
    return hits


def call_name(node: ast.Call) -> str:
    func = node.func
    parts: list[str] = []
    while isinstance(func, ast.Attribute):
        parts.append(func.attr)
        func = func.value
    if isinstance(func, ast.Name):
        parts.append(func.id)
    return ".".join(reversed(parts))


def ast_scan(py_files: list[Path], root: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    sast: list[dict[str, Any]] = []
    secret_logging: list[dict[str, Any]] = []
    for path in py_files:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
        except (SyntaxError, ValueError, OSError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = call_name(node)
            keywords = {k.arg: k.value for k in node.keywords if k.arg}
            if name in DANGEROUS_CALLS:
                severity = DANGEROUS_CALLS[name]
                shell = keywords.get("shell")
                if name.startswith("subprocess") and isinstance(shell, ast.Constant) and shell.value is True:
                    severity = "high"
                sast.append({"file": rel(path, root), "line": node.lineno, "issue": name, "severity": severity})
            verify = keywords.get("verify")
            if isinstance(verify, ast.Constant) and verify.value is False:
                sast.append({"file": rel(path, root), "line": node.lineno, "issue": "TLS verify=False", "severity": "high"})
            if name in ("print", "logging.info", "logging.debug", "logging.warning", "logger.info", "logger.debug", "log.info"):
                for arg in node.args:
                    for sub in ast.walk(arg):
                        if isinstance(sub, ast.Name) and SECRET_NAME_RE.search(sub.id):
                            secret_logging.append({"file": rel(path, root), "line": node.lineno, "variable": sub.id})
    return sast, secret_logging


def run_bandit(root: Path, config: UserParameters) -> list[dict[str, Any]] | None:
    exe = shutil.which("bandit")
    if not exe:
        return None
    cmd = [exe, "-r", str(root), "-f", "json", "-q", "-x", ",".join(str(root / d) for d in config.exclude_dirs)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        data = json.loads(proc.stdout or "{}")
    except (subprocess.SubprocessError, json.JSONDecodeError):
        return None
    return [
        {
            "file": rel(Path(r["filename"]), root),
            "line": r.get("line_number"),
            "issue": f"{r.get('test_id')} {r.get('issue_text')}",
            "severity": r.get("issue_severity", "").lower(),
            "confidence": r.get("issue_confidence", "").lower(),
        }
        for r in data.get("results", [])
    ]


def parse_requirements(path: Path) -> list[tuple[str, bool]]:
    deps: list[tuple[str, bool]] = []
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith(("-", "git+", "http")):
            continue
        deps.append((line, "==" in line or "===" in line))
    return deps


def run_pip_audit(req: Path, all_pinned: bool) -> tuple[list[dict[str, Any]] | None, str]:
    exe = shutil.which("pip-audit")
    if not exe:
        return None, "pip-audit not installed"
    cmd = [exe, "-r", str(req), "--format", "json", "--progress-spinner", "off"]
    if all_pinned:
        # Exact pins can be audited as listed, without resolving into a temporary venv.
        cmd += ["--no-deps", "--disable-pip"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        data = json.loads(proc.stdout or "{}")
    except subprocess.TimeoutExpired:
        return None, "pip-audit timed out"
    except json.JSONDecodeError:
        message = " ".join((proc.stderr or proc.stdout or "pip-audit returned no JSON").split())
        return None, message[-300:]
    vulns = []
    for dep in data.get("dependencies", []):
        for v in dep.get("vulns", []):
            vulns.append({"package": dep.get("name"), "version": dep.get("version"), "id": v.get("id"), "fix": v.get("fix_versions")})
    return vulns, "ok"


def run_modelscan(path: Path) -> dict[str, Any] | None:
    exe = shutil.which("modelscan")
    if not exe:
        return None
    try:
        proc = subprocess.run([exe, "-p", str(path), "-r", "json"], capture_output=True, text=True, timeout=600)
        return json.loads(proc.stdout or "{}")
    except (subprocess.SubprocessError, json.JSONDecodeError):
        return None


def run_tool(config: UserParameters, args: ToolParameters) -> Any:
    if not ASSESSMENT_ID_RE.match(args.assessment_id):
        return {"error": f"Invalid assessment_id: {args.assessment_id!r}"}
    try:
        root = resolve_target(config, args.target_path)
    except ValueError as exc:
        return {"error": str(exc)}

    files = iter_files(root, config)
    py_files = [f for f in files if f.suffix == ".py"]
    findings: list[dict[str, Any]] = []
    details: dict[str, Any] = {"target": str(root), "files_scanned": len(files), "engines": []}

    secret_hits = scan_secrets(files, root, config)
    ds_hits = run_detect_secrets(root)
    details["engines"].append("regex-secrets")
    if ds_hits is not None:
        details["engines"].append("detect-secrets")
        known = {(h["file"], h["line"]) for h in secret_hits}
        secret_hits += [h for h in ds_hits if (h["file"], h["line"]) not in known]
    details["secrets"] = secret_hits[:50]
    findings.append({
        "check_id": "SEC-01",
        "status": "fail" if secret_hits else "pass",
        "evidence": f"{len(secret_hits)} potential secret(s): "
        + "; ".join(f"{h['file']}:{h['line']} {h['type']} {h['value']}" for h in secret_hits[:5])
        if secret_hits else "No hard-coded secrets detected",
        "asset": str(root),
    })

    cred_files = [rel(f, root) for f in files if CREDENTIAL_FILES.search(f.name)]
    findings.append({
        "check_id": "SEC-03",
        "status": "fail" if cred_files else "pass",
        "evidence": "Credential files present: " + ", ".join(cred_files[:10]) if cred_files else "No credential files committed",
        "asset": str(root),
    })

    ast_sast, secret_logging = ast_scan(py_files, root)
    findings.append({
        "check_id": "SEC-04",
        "status": "partial" if secret_logging else "pass",
        "evidence": "Secret-like variables printed/logged: "
        + "; ".join(f"{h['file']}:{h['line']} {h['variable']}" for h in secret_logging[:5])
        if secret_logging else "No secret-like variables passed to print/logging",
        "asset": str(root),
    })

    bandit = run_bandit(root, config)
    if bandit is not None:
        details["engines"].append("bandit")
        sast = [b for b in bandit if b["confidence"] in ("medium", "high")]
        sast += [a for a in ast_sast if a["issue"] == "TLS verify=False"]
    else:
        details["engines"].append("ast-sast")
        sast = ast_sast
    high = [s for s in sast if s["severity"] == "high"]
    medium = [s for s in sast if s["severity"] == "medium"]
    details["sast"] = sast[:100]
    findings.append({
        "check_id": "SCM-01",
        "status": "fail" if high else ("partial" if medium else "pass"),
        "evidence": f"{len(high)} high / {len(medium)} medium SAST findings. "
        + "; ".join(f"{s['file']}:{s['line']} {s['issue'][:80]}" for s in (high or medium)[:5]),
        "asset": str(root),
    })

    req_files = [f for f in files if f.name.startswith("requirements") and f.suffix == ".txt"]
    deps = [(str(r), d, pinned) for r in req_files for d, pinned in parse_requirements(r)]
    if deps:
        pinned_ratio = sum(1 for _, _, p in deps if p) / len(deps)
        unpinned = [f"{rel(Path(r), root)}: {d}" for r, d, p in deps if not p]
        findings.append({
            "check_id": "SCM-03",
            "status": "pass" if pinned_ratio == 1 else ("partial" if pinned_ratio >= 0.5 else "fail"),
            "evidence": f"{round(pinned_ratio * 100)}% of {len(deps)} dependencies pinned"
            + (". Unpinned: " + ", ".join(unpinned[:8]) if unpinned else ""),
            "asset": str(root),
        })
    else:
        findings.append({"check_id": "SCM-03", "status": "not_applicable", "evidence": "No requirements*.txt found"})

    req_files = [r for r in req_files if parse_requirements(r)]
    if config.run_pip_audit and req_files:
        all_vulns: list[dict[str, Any]] = []
        errors: list[str] = []
        for req in req_files:
            vulns, status = run_pip_audit(req, all(p for _, p in parse_requirements(req)))
            if vulns is None:
                errors.append(f"{rel(req, root)}: {status}")
            else:
                all_vulns += [dict(v, requirements=rel(req, root)) for v in vulns]
        details["vulnerabilities"] = all_vulns[:100]
        if all_vulns:
            status, evidence = "fail", f"{len(all_vulns)} known vulnerabilities: " + "; ".join(
                f"{v['package']} {v['version']} {v['id']}" for v in all_vulns[:6]
            )
        elif errors and len(errors) == len(req_files):
            status, evidence = "not_assessed", "pip-audit could not run: " + "; ".join(errors[:3])
        else:
            status, evidence = ("partial" if errors else "pass"), "No known vulnerabilities" + (
                f" (could not audit: {'; '.join(errors[:3])})" if errors else ""
            )
        findings.append({"check_id": "SCM-02", "status": status, "evidence": evidence, "asset": str(root)})
    else:
        findings.append({"check_id": "SCM-02", "status": "not_assessed", "evidence": "pip-audit disabled or no requirements files"})

    model_files = [f for f in files if f.suffix.lower() in MODEL_PICKLE_EXT]
    if not model_files:
        findings.append({"check_id": "SCM-05", "status": "not_applicable", "evidence": "No pickle-based model artifacts found"})
    else:
        report = run_modelscan(root)
        names = ", ".join(rel(f, root) for f in model_files[:5])
        if report is None:
            findings.append({
                "check_id": "SCM-05", "status": "partial",
                "evidence": f"{len(model_files)} pickle-based artifacts not verified (install modelscan): {names}",
                "asset": str(root),
            })
        else:
            issues = report.get("issues", [])
            findings.append({
                "check_id": "SCM-05", "status": "fail" if issues else "pass",
                "evidence": f"modelscan: {len(issues)} unsafe operator(s) in {len(model_files)} artifacts ({names})",
                "asset": str(root),
            })

    path = write_findings(config.evidence_root, args.assessment_id, findings, details)
    return {
        "tool": TOOL_NAME,
        "target": str(root),
        "files_scanned": len(files),
        "engines": details["engines"],
        "findings": [{k: f[k] for k in ("check_id", "status", "evidence")} for f in findings],
        "evidence_file": str(path),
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
