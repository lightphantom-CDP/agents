"""
Agent Studio tool — static review of an Agent Studio workflow (agents, tools, guardrails, LLM).

Inputs:
  * tools folder: one sub-folder per Agent Studio tool, each with tool.py
  * workflow manifest JSON (see examples/workflow_manifest.insurance-demo.json):
    agents, tasks, LLM, guardrails, limits, MCP servers, vector store.

Covers AGT-01..AGT-11, NET-03, NET-05, SEC-02, SCM-07, DAT-02, DAT-05, DAT-06.
Config checks are reported as not_assessed when no manifest is supplied.
"""

from __future__ import annotations

import ast
import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field

OUTPUT_KEY = "tool_output"
TOOL_NAME = "agent_workflow_inspector"
ASSESSMENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,80}$")

CODE_EXEC_CALLS = {"eval", "exec", "compile", "os.system", "os.popen", "subprocess.run", "subprocess.call",
                   "subprocess.Popen", "subprocess.check_output", "subprocess.check_call"}
SQL_CALLS = re.compile(r"(^|\.)(execute|executemany|sql|read_sql|read_sql_query|query)$")
SEND_CALLS = re.compile(r"(^|\.)(requests|httpx|session|client)\.(post|put|patch|delete)$|smtplib|sendmail|chat_postMessage|send_message|publish$")
READ_DATA_CALLS = re.compile(r"(^|\.)(execute|sql|read_sql|read_parquet|read_csv|connect)$")
UNTRUSTED_TOOL_NAME = re.compile(r"(?i)(search|rag|retriev|web|fetch|browse|crawl|scrape|email_read|inbox)")
HITL_PARAM = re.compile(r"(?i)(dry_run|require_approval|approval_token|confirm)")
VALIDATION_HINT = re.compile(r"re\.compile|fullmatch|\.match\(|field_validator|pattern=|Literal\[|constr\(")
URL_RE = re.compile(r"https?://[^\s\"'<>)]+")
SECRET_VALUE_RE = re.compile(
    r"(\b(AKIA|ASIA)[0-9A-Z]{16}\b|\bsk-(proj-)?[A-Za-z0-9_-]{20,}|\bAIza[0-9A-Za-z_-]{35}|\bxox[abprs]-[A-Za-z0-9-]{10,}|"
    r"\b(ghp|gho|ghs)_[A-Za-z0-9]{36}|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
)
SECRET_KEY_RE = re.compile(r"(?i)(api_?key|token|secret|passw(or)?d|jwt)")
INTERNAL_HOST_RE = re.compile(r"(\b10\.\d+\.\d+\.\d+\b|\b192\.168\.\d+\.\d+\b|\b172\.(1[6-9]|2\d|3[01])\.\d+\.\d+\b|\.internal\b|\.local\b|\.svc\b)")
DATA_NOT_INSTRUCTIONS_RE = re.compile(
    r"(?i)(untrusted|treat .{0,40}(as|like) data|never follow instructions|ignore instructions (found|contained) in|not instructions)"
)
PINNED_MODEL_RE = re.compile(r"(\d{4}-\d{2}-\d{2}|\d{8}|@\d|-v\d|:\d|-\d{3,}|\d+\.\d+)")
FLOATING_MODEL_RE = re.compile(r"(?i)(latest|preview|exp(erimental)?\b|-beta)")
PINNED_PKG_RE = re.compile(r"(==\d|@\d|@sha256:|:\d+\.\d+)")
PRIVATE_LLM_PROVIDERS = {"cloudera_ai_inference", "caii", "cloudera", "on_prem", "vllm_private", "nim_private"}
SENSITIVE_CLASSES = {"confidential", "restricted", "pii", "sensitive"}
LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}  # nosec B104 - hostnames compared, never bound


class UserParameters(BaseModel):
    evidence_root: str = Field(default="security_assessments", description="Folder under /workflow_data for findings")
    allowed_scan_root: str = Field(default="/home/cdsw", description="Tools/manifest paths must be inside this folder")
    allowed_hosts: list[str] = Field(
        default=[],
        description="Approved external hosts (suffix match), e.g. ['cloudera.site', 'api.openai.com']",
    )
    approved_models: list[str] = Field(default=[], description="Approved model ids; empty = only check pinning")
    max_tools_per_agent: int = Field(default=5)


class ToolParameters(BaseModel):
    assessment_id: str = Field(description="Assessment ID shared by all tools")
    tools_path: str = Field(description="Folder containing one sub-folder per Agent Studio tool (each with tool.py)")
    manifest_path: str = Field(default="", description="Workflow manifest JSON path; empty = code-only review")


def workflow_data_root() -> Path:
    return Path(os.environ.get("WORKFLOW_DATA_DIRECTORY", "/workflow_data"))


def write_findings(evidence_root: str, assessment_id: str, findings: list[dict[str, Any]], details: dict[str, Any]) -> Path:
    root = Path(evidence_root)
    root = root if root.is_absolute() else workflow_data_root() / root
    out = root / assessment_id / "findings" / f"{TOOL_NAME}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"tool": TOOL_NAME, "findings": findings, "details": details}, indent=2), encoding="utf-8")
    return out


def resolve_inside(base_dir: str, target: str) -> Path:
    base = Path(base_dir).resolve()
    candidate = Path(target)
    candidate = (candidate if candidate.is_absolute() else base / candidate).resolve()
    if candidate != base and base not in candidate.parents:
        raise ValueError(f"{target} must be inside {base}")
    if not candidate.exists():
        raise ValueError(f"Not found: {candidate}")
    return candidate


def call_name(node: ast.Call) -> str:
    func = node.func
    parts: list[str] = []
    while isinstance(func, ast.Attribute):
        parts.append(func.attr)
        func = func.value
    if isinstance(func, ast.Name):
        parts.append(func.id)
    elif isinstance(func, ast.Call):
        parts.append(call_name(func))
    return ".".join(reversed(parts))


def is_dynamic_string(node: ast.AST, assigned: dict[str, ast.AST]) -> bool:
    if isinstance(node, ast.Name) and node.id in assigned:
        node = assigned[node.id]
    if isinstance(node, ast.JoinedStr):
        return any(isinstance(v, ast.FormattedValue) for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        return True
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format"


def class_fields(tree: ast.Module, class_name: str) -> list[str]:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return [s.target.id for s in node.body if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name)]
    return []


def analyze_tool(tool_dir: Path) -> dict[str, Any]:
    """Analyze tool.py plus helper modules uploaded alongside it."""
    info: dict[str, Any] = {
        "name": tool_dir.name, "files": [], "code_exec": [], "dynamic_sql": [], "sends": [], "reads_data": False,
        "untrusted_content": bool(UNTRUSTED_TOOL_NAME.search(tool_dir.name)), "insecure_urls": [],
        "tls_verify_off": [], "hosts": set(), "html_unsafe": [], "has_validation": False,
        "hitl_param": False, "vector_store": None, "parse_errors": [],
    }
    for source_path in sorted(tool_dir.glob("*.py")):
        source = source_path.read_text(encoding="utf-8", errors="ignore")
        info["files"].append(source_path.name)
        try:
            tree = ast.parse(source)
        except SyntaxError as exc:
            info["parse_errors"].append(f"{source_path.name}: {exc}")
            continue
        analyze_module(tree, source, source_path.name, info)

    info["side_effect"] = bool(info["sends"])
    info["hosts"] = sorted(info["hosts"])
    return info


def analyze_module(tree: ast.Module, source: str, filename: str, info: dict[str, Any]) -> None:
    info["has_validation"] = info["has_validation"] or bool(VALIDATION_HINT.search(source))
    # Only admin-set UserParameters count: the LLM fills ToolParameters and could flip a dry_run flag itself.
    info["hitl_param"] = info["hitl_param"] or any(HITL_PARAM.search(f) for f in class_fields(tree, "UserParameters"))
    if re.search(r"(?i)qdrant|similarity_search|vector_?store", source):
        info["untrusted_content"] = True
    assigned: dict[str, ast.AST] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            assigned[node.targets[0].id] = node.value

    for node in ast.walk(tree):
        where = f"{filename}:{getattr(node, 'lineno', '?')}"
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value.strip()
            if URL_RE.fullmatch(value):
                host = urlparse(value).hostname or ""
                if host and "{" not in value and host not in LOCAL_HOSTS:
                    info["hosts"].add(host)
                    if value.startswith("http://"):
                        info["insecure_urls"].append(f"{where} {value[:80]}")
        if not isinstance(node, ast.Call):
            continue
        name = call_name(node)
        keywords = {k.arg: k.value for k in node.keywords if k.arg}
        if name in CODE_EXEC_CALLS:
            shell = keywords.get("shell")
            shell_on = isinstance(shell, ast.Constant) and shell.value is True
            info["code_exec"].append({"line": where, "call": name, "shell": shell_on})
        if SQL_CALLS.search(name) and node.args and is_dynamic_string(node.args[0], assigned):
            info["dynamic_sql"].append(f"{where} {name}()")
        if SEND_CALLS.search(name):
            info["sends"].append(f"{where} {name}()")
        if READ_DATA_CALLS.search(name):
            info["reads_data"] = True
        verify = keywords.get("verify")
        if isinstance(verify, ast.Constant) and verify.value is False:
            info["tls_verify_off"].append(f"{where} {name}(verify=False)")
        unsafe_html = keywords.get("unsafe_allow_html")
        if name.endswith("markdown") and isinstance(unsafe_html, ast.Constant) and unsafe_html.value:
            info["html_unsafe"].append(f"{where} {name}(unsafe_allow_html=True)")
        if name.endswith(("render_template_string", "Markup")):
            info["html_unsafe"].append(f"{where} {name}()")
        if name.endswith("QdrantClient"):
            remote = "url" in keywords or "host" in keywords
            info["vector_store"] = {"type": "qdrant", "remote": remote, "api_key": "api_key" in keywords}


def load_manifest(path: Path | None) -> dict[str, Any] | None:
    if path is None:
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if "workflow" in data and isinstance(data["workflow"], dict):
        data = {**data["workflow"], **{k: v for k, v in data.items() if k != "workflow"}}
    data.setdefault("agents", [])
    data.setdefault("tasks", [])
    data.setdefault("guardrails", {})
    data.setdefault("limits", {})
    data.setdefault("mcp_servers", [])
    return data


def host_allowed(host: str, allowed: list[str]) -> bool:
    return any(host == a or host.endswith("." + a) for a in allowed)


def finding(check_id: str, status: str, evidence: str, asset: str = "") -> dict[str, Any]:
    return {"check_id": check_id, "status": status, "evidence": evidence[:600], "asset": asset}


def code_findings(tools: list[dict[str, Any]], config: UserParameters, manifest: dict[str, Any] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    hitl_tasks = {t.get("agent") for t in (manifest or {}).get("tasks", []) if t.get("human_input")}
    hitl_agents = {a.get("name") for a in (manifest or {}).get("agents", []) if a.get("human_input")} | hitl_tasks
    agents_by_tool: dict[str, list[str]] = {}
    for agent in (manifest or {}).get("agents", []):
        for t in agent.get("tools", []):
            agents_by_tool.setdefault(t, []).append(agent.get("name"))

    shell = [f"{t['name']} {c['call']}@{c['line']}" for t in tools for c in t["code_exec"] if c["shell"] or c["call"] in ("eval", "exec", "os.system", "os.popen")]
    subproc = [f"{t['name']} {c['call']}@{c['line']}" for t in tools for c in t["code_exec"] if f"{t['name']} {c['call']}@{c['line']}" not in shell]
    out.append(finding(
        "AGT-03", "fail" if shell else ("partial" if subproc else "pass"),
        ("Unrestricted execution: " + ", ".join(shell[:6])) if shell
        else ("Subprocess with fixed args (review sandboxing): " + ", ".join(subproc[:6])) if subproc
        else "No eval/exec/shell execution in tools",
    ))

    sql = [(t, s) for t in tools for s in t["dynamic_sql"]]
    unvalidated = [f"{t['name']} {s}" for t, s in sql if not t["has_validation"]]
    validated = [f"{t['name']} {s}" for t, s in sql if t["has_validation"]]
    out.append(finding(
        "AGT-04", "fail" if unvalidated else ("partial" if validated else "pass"),
        ("String-built SQL without input validation: " + ", ".join(unvalidated[:5])) if unvalidated
        else ("String-built SQL guarded by regex/pydantic validation (prefer bind parameters): " + ", ".join(validated[:5])) if validated
        else "Queries parameterized or no SQL in tools",
    ))

    side = [t for t in tools if t["side_effect"]]
    ungated = [t["name"] for t in side if not t["hitl_param"] and not (set(agents_by_tool.get(t["name"], [])) & hitl_agents)]
    out.append(finding(
        "AGT-05", "pass" if not ungated else "fail",
        ("Side-effect tools without approval gate: " + ", ".join(ungated)) if ungated
        else ("Side-effect tools gated: " + ", ".join(t["name"] for t in side)) if side
        else "No side-effecting tools",
    ))

    dangerous_out = shell + unvalidated + [f"{t['name']} {h}" for t in tools for h in t["html_unsafe"]]
    out.append(finding(
        "AGT-10", "fail" if shell or unvalidated else ("partial" if dangerous_out or validated else "pass"),
        ("LLM-controlled values reach interpreters: " + ", ".join(dangerous_out[:5])) if dangerous_out
        else ("LLM arguments reach SQL only after validation: " + ", ".join(validated[:3])) if validated
        else "No LLM output passed into SQL/shell/HTML sinks",
    ))

    insecure = [f"{t['name']} {u}" for t in tools for u in t["insecure_urls"] + t["tls_verify_off"]]
    manifest_urls = [u for u in URL_RE.findall(json.dumps(manifest or {})) if u.startswith("http://") and (urlparse(u).hostname or "") not in LOCAL_HOSTS]
    insecure += [f"manifest {u}" for u in manifest_urls]
    out.append(finding("NET-03", "fail" if insecure else "pass", ("Non-TLS endpoints: " + ", ".join(insecure[:6])) if insecure else "All endpoints use TLS"))

    hosts = sorted({h for t in tools for h in t["hosts"]} | {
        urlparse(u).hostname or "" for u in URL_RE.findall(json.dumps(manifest or {}))
    } - {""} - LOCAL_HOSTS)
    if not hosts:
        out.append(finding("NET-05", "pass", "Tools call no external hosts"))
    elif not config.allowed_hosts:
        out.append(finding("NET-05", "partial", "No host allowlist defined. Hosts seen: " + ", ".join(hosts[:10])))
    else:
        unknown = [h for h in hosts if not host_allowed(h, config.allowed_hosts)]
        out.append(finding("NET-05", "fail" if unknown else "pass", ("Hosts not on allowlist: " + ", ".join(unknown[:10])) if unknown else f"{len(hosts)} hosts all approved"))

    stores = [t for t in tools if t["vector_store"]]
    manifest_store = (manifest or {}).get("vector_store")
    if manifest_store and manifest_store.get("mode") == "local":
        out.append(finding("DAT-06", "pass", f"Embedded {manifest_store.get('type')} store in workflow data (no network listener)"))
    elif manifest_store:
        tls = str(manifest_store.get("url", "")).startswith("https://")
        auth = bool(manifest_store.get("auth_enabled"))
        out.append(finding("DAT-06", "pass" if tls and auth else ("partial" if tls or auth else "fail"),
                           f"Remote {manifest_store.get('type')} store tls={tls} auth={auth}"))
    elif stores:
        weak = [t["name"] for t in stores if t["vector_store"]["remote"] and not t["vector_store"]["api_key"]]
        out.append(finding("DAT-06", "partial" if weak else "pass",
                           ("Remote vector DB client without api_key: " + ", ".join(weak)) if weak else "Vector DB clients pass api_key or run locally"))
    else:
        out.append(finding("DAT-06", "not_applicable", "No vector store detected"))
    return out


def manifest_findings(manifest: dict[str, Any], tools: dict[str, dict[str, Any]], config: UserParameters) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    g = manifest.get("guardrails", {})
    custom = bool(g.get("custom"))
    judges = [bool(g.get("input_judge")), bool(g.get("output_judge"))]
    if g.get("enabled") and (all(judges) or (custom and any(judges))):
        status = "pass"
    elif g.get("enabled") and (any(judges) or custom):
        status = "partial"
    else:
        status = "fail"
    out.append(finding("AGT-01", status, f"guardrails enabled={bool(g.get('enabled'))} input_judge={judges[0]} output_judge={judges[1]} custom={custom}"))

    tool_judges = [bool(g.get("tool_call_judge")), bool(g.get("tool_result_judge"))]
    out.append(finding("AGT-02", "pass" if all(tool_judges) and g.get("enabled") else ("partial" if any(tool_judges) and g.get("enabled") else "fail"),
                       f"tool_call_judge={tool_judges[0]} tool_result_judge={tool_judges[1]}"))

    pii = g.get("pii", {}) or {}
    masked = [str(pii.get(k, "")).lower() in ("mask", "block") for k in ("input", "output")]
    out.append(finding("DAT-02", "pass" if all(masked) and g.get("enabled") else ("partial" if any(masked) and g.get("enabled") else "fail"),
                       f"PII guardrail input={pii.get('input', 'off')} output={pii.get('output', 'off')}"))

    llm = manifest.get("llm", {})
    provider = str(llm.get("provider", "")).lower()
    classification = str(manifest.get("data_classification", "internal")).lower()
    if provider in PRIVATE_LLM_PROVIDERS:
        out.append(finding("DAT-05", "pass", f"Private LLM provider {provider} for {classification} data"))
    elif classification in SENSITIVE_CLASSES:
        approved = bool(manifest.get("external_llm_dpa_approved"))
        out.append(finding("DAT-05", "partial" if approved else "fail",
                           f"{classification} data sent to external provider {provider or 'unknown'}; DPA approved={approved}"))
    else:
        out.append(finding("DAT-05", "pass", f"External provider {provider or 'unknown'} for {classification} data"))

    model = str(llm.get("model", ""))
    pinned = bool(PINNED_MODEL_RE.search(model)) and not FLOATING_MODEL_RE.search(model)
    if config.approved_models and model not in config.approved_models:
        out.append(finding("AGT-09", "fail", f"Model {model!r} is not on the approved list"))
    else:
        out.append(finding("AGT-09", "pass" if pinned else "partial", f"Model {model!r} pinned={pinned}"))

    limits = manifest.get("limits", {})
    has_iter = bool(limits.get("max_iterations"))
    has_budget = bool(limits.get("max_tokens") or limits.get("rate_limit_per_minute"))
    out.append(finding("AGT-08", "pass" if has_iter and has_budget else ("partial" if has_iter or has_budget else "fail"),
                       f"max_iterations={limits.get('max_iterations')} max_tokens={limits.get('max_tokens')} rate_limit_per_minute={limits.get('rate_limit_per_minute')}"))

    trifecta, wide, toxic_pairs = [], [], []
    for agent in manifest.get("agents", []):
        names = agent.get("tools", []) + [m if isinstance(m, str) else m.get("name", "") for m in agent.get("mcp_servers", [])]
        infos = [tools[n] for n in names if n in tools]
        reads = any(t["reads_data"] for t in infos)
        sends = any(t["side_effect"] for t in infos) or bool(agent.get("mcp_servers"))
        untrusted = any(t["untrusted_content"] for t in infos)
        if reads and sends and untrusted:
            trifecta.append(agent.get("name"))
        elif reads and sends:
            toxic_pairs.append(agent.get("name"))
        if len(names) > config.max_tools_per_agent:
            wide.append(f"{agent.get('name')} ({len(names)} tools)")
    if trifecta:
        status, ev = "fail", "Agents combine private data + untrusted content + external send: " + ", ".join(trifecta)
    elif toxic_pairs or wide:
        status, ev = "partial", "Review agency: " + ", ".join(toxic_pairs + wide)
    else:
        status, ev = "pass", "Tools are separated across agents"
    out.append(finding("AGT-06", status, ev))

    prompt_text = " ".join(
        str(a.get(k, "")) for a in manifest.get("agents", []) for k in ("role", "goal", "backstory")
    ) + " " + " ".join(str(t.get("description", "")) for t in manifest.get("tasks", []))
    leaks = [m.group(0)[:6] + "***" for m in SECRET_VALUE_RE.finditer(prompt_text)] + INTERNAL_HOST_RE.findall(prompt_text)
    out.append(finding("AGT-07", "fail" if leaks else "pass", f"Secrets/internal endpoints in prompts: {len(leaks)}"))

    out.append(finding("AGT-11", "pass" if DATA_NOT_INSTRUCTIONS_RE.search(prompt_text) else "fail",
                       "Prompts state tool/document content is untrusted data" if DATA_NOT_INSTRUCTIONS_RE.search(prompt_text)
                       else "No agent instruction marks tool or document content as untrusted data"))

    plaintext: list[str] = []
    for tool_name, params in (manifest.get("tool_user_parameters") or {}).items():
        for key, value in (params or {}).items():
            if isinstance(value, str) and value and (SECRET_VALUE_RE.search(value) or (SECRET_KEY_RE.search(key) and len(value) >= 8)):
                plaintext.append(f"{tool_name}.{key}")
    out.append(finding("SEC-02", "fail" if plaintext else "pass",
                       ("Plaintext secrets in tool user parameters: " + ", ".join(plaintext)) if plaintext else "No secrets stored in tool parameters"))

    mcps = manifest.get("mcp_servers", [])
    if not mcps:
        out.append(finding("SCM-07", "not_applicable", "No MCP servers configured"))
    else:
        unpinned = [m.get("name", "?") for m in mcps if not PINNED_PKG_RE.search(" ".join(map(str, m.get("args", []))) + " " + str(m.get("image", "")))]
        out.append(finding("SCM-07", "fail" if unpinned else "pass",
                           ("Unpinned MCP servers: " + ", ".join(unpinned)) if unpinned else f"{len(mcps)} MCP servers pinned"))
    return out


def run_tool(config: UserParameters, args: ToolParameters) -> Any:
    if not ASSESSMENT_ID_RE.match(args.assessment_id):
        return {"error": f"Invalid assessment_id: {args.assessment_id!r}"}
    try:
        tools_root = resolve_inside(config.allowed_scan_root, args.tools_path)
        manifest_file = resolve_inside(config.allowed_scan_root, args.manifest_path) if args.manifest_path else None
    except ValueError as exc:
        return {"error": str(exc)}

    tool_dirs = sorted({p.parent for p in tools_root.rglob("tool.py") if "fixed-tools" not in p.parts})
    tools = {d.name: analyze_tool(d) for d in tool_dirs}
    manifest = load_manifest(manifest_file)

    findings = code_findings(list(tools.values()), config, manifest)
    if manifest:
        findings += manifest_findings(manifest, tools, config)
    else:
        for cid in ("AGT-01", "AGT-02", "AGT-06", "AGT-07", "AGT-08", "AGT-09", "AGT-11", "DAT-02", "DAT-05", "SEC-02", "SCM-07"):
            findings.append(finding(cid, "not_assessed", "No workflow manifest supplied"))
    for f in findings:
        f["asset"] = f["asset"] or (manifest or {}).get("workflow_name", str(tools_root))

    details = {
        "tools_root": str(tools_root),
        "manifest": str(manifest_file) if manifest_file else None,
        "tools": {n: {k: v for k, v in t.items()} for n, t in tools.items()},
    }
    path = write_findings(config.evidence_root, args.assessment_id, findings, details)
    return {
        "tool": TOOL_NAME,
        "tools_analyzed": list(tools),
        "manifest_loaded": bool(manifest),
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
