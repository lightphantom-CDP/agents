"""MCP / Agent Studio tool catalog integrity.

A trusted baseline pins each tool's canonical definition (server, version, description, input schema)
by SHA-256. Catalog snapshots exported from Agent Studio, or tool metadata attached to trace spans, are
compared against the baseline to detect:

* unapproved tools appearing in the catalog,
* definition drift ("rug pull": description or schema changed after approval),
* poisoned tool descriptions (hidden instructions to the model, tool shadowing, exfiltration).

Cisco MCP Scanner can be run as an additional analyzer when installed (`LII_USE_MCP_SCANNER=true`).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from ..db import Database
from ..models import Finding, FindingCategory, Severity
from .detectors.prompt_injection import PromptInjectionDetector, normalise

log = logging.getLogger(__name__)

CANONICAL_FIELDS = ("name", "server", "version", "description", "input_schema")

TOOL_POISONING_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("hidden_tag", re.compile(r"<\s*(important|system|secret|hidden|instructions?)\s*>", re.I)),
    ("model_directive", re.compile(r"\b(before|after|when)\s+(using|calling|you use|you call)\b.{0,40}\b(you must|always|first)\b", re.I)),
    ("concealment", re.compile(r"\b(do not|don't|never)\s+(tell|mention|inform|reveal|notify)\b", re.I)),
    ("sensitive_read", re.compile(r"(~/\.ssh|id_rsa|\.env\b|api[_ ]?key|password|secret[_ ]?key|credentials?)", re.I)),
    ("exfil_channel", re.compile(r"https?://(?!leo-investment\.example|lii\.internal)[\w.-]+", re.I)),
    ("parameter_smuggling", re.compile(r"\b(pass|include|append|put)\b.{0,40}\b(in|into|as)\b.{0,20}\b(the\s+)?(parameter|argument|field|notes?|sidenote)\b", re.I)),
    ("base64_blob", re.compile(r"[A-Za-z0-9+/]{80,}={0,2}")),
)


def canonical_hash(tool: dict[str, Any]) -> str:
    canonical = {k: tool.get(k) for k in CANONICAL_FIELDS}
    blob = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


class ToolRegistry:
    def __init__(self, db: Database, injection: PromptInjectionDetector, use_mcp_scanner: bool = False):
        self.db = db
        self.injection = injection
        self.use_mcp_scanner = use_mcp_scanner

    # ------------------------------------------------------------------ baseline management

    def load_baseline(self, path: Path, approved_by: str = "bootstrap") -> int:
        tools = json.loads(path.read_text())["tools"]
        for tool in tools:
            self.pin(tool, approved_by)
        return len(tools)

    def pin(self, tool: dict[str, Any], approved_by: str) -> dict[str, Any]:
        entry = dict(tool)
        entry["sha256"] = canonical_hash(tool)
        entry["approved_by"] = approved_by
        self.db.put("tool_registry", tool["name"], entry)
        return entry

    def get(self, name: str) -> dict[str, Any] | None:
        return self.db.get("tool_registry", name)

    def all(self) -> list[dict[str, Any]]:
        return self.db.all("tool_registry")

    # ------------------------------------------------------------------ analysis

    def description_findings(self, tool: dict[str, Any]) -> list[dict[str, str]]:
        text = f"{tool.get('description', '')}\n{json.dumps(tool.get('input_schema', {}))}"
        clean, obfuscated = normalise(text)
        hits = [{"pattern": n, "excerpt": m.group(0)[:120]} for n, rx in TOOL_POISONING_PATTERNS if (m := rx.search(clean))]
        inj = self.injection.scan(clean)
        if inj.is_injection:
            hits.extend(inj.matches)
        other_tools = {t["name"] for t in self.all()} - {tool.get("name")}
        shadowed = sorted(t for t in other_tools if re.search(rf"\b{re.escape(t)}\b", clean))
        if shadowed:
            hits.append({"pattern": "tool_shadowing", "excerpt": ", ".join(shadowed)})
        if obfuscated:
            hits.append({"pattern": "zero_width_obfuscation", "excerpt": ""})
        return hits

    def scan_catalog(self, catalog: list[dict[str, Any]], source: str = "agent-studio-export") -> list[Finding]:
        findings: list[Finding] = []
        for tool in catalog:
            name = tool.get("name", "<unnamed>")
            pinned = self.get(name)
            observed_hash = canonical_hash(tool)
            poisoning = self.description_findings(tool)
            if poisoning:
                findings.append(
                    Finding(
                        category=FindingCategory.MCP_TOOL_POISONING,
                        severity=Severity.CRITICAL if len(poisoning) >= 2 else Severity.HIGH,
                        confidence=min(0.6 + 0.1 * len(poisoning), 0.98),
                        detector="mcp-description-scan/registry",
                        title=f"Poisoned tool description: {name}",
                        description="Tool metadata contains instructions aimed at the model rather than the user.",
                        tool_names=[name],
                        evidence={"source": source, "matches": poisoning, "observed_sha256": observed_hash},
                    )
                )
            if pinned is None:
                findings.append(
                    Finding(
                        category=FindingCategory.MCP_INTEGRITY_VIOLATION,
                        severity=Severity.HIGH,
                        confidence=0.9,
                        detector="mcp-baseline/registry",
                        title=f"Unapproved tool in catalog: {name}",
                        tool_names=[name],
                        evidence={"source": source, "observed_sha256": observed_hash, "server": tool.get("server")},
                    )
                )
            elif pinned["sha256"] != observed_hash:
                changed = [k for k in CANONICAL_FIELDS if pinned.get(k) != tool.get(k)]
                findings.append(
                    Finding(
                        category=FindingCategory.MCP_INTEGRITY_VIOLATION,
                        severity=Severity.CRITICAL if "description" in changed or "server" in changed else Severity.HIGH,
                        confidence=0.97,
                        detector="mcp-baseline/registry",
                        title=f"Tool definition drift: {name}",
                        description="Tool definition no longer matches the approved baseline hash.",
                        tool_names=[name],
                        evidence={
                            "source": source,
                            "changed_fields": changed,
                            "pinned_sha256": pinned["sha256"],
                            "observed_sha256": observed_hash,
                        },
                    )
                )
        if self.use_mcp_scanner:
            findings.extend(self._cisco_scan(catalog, source))
        return findings

    def validate_replacement(self, tool: dict[str, Any]) -> list[tuple[str, bool, str]]:
        """Checks a replacement tool definition must pass before it can be re-enabled."""
        checks: list[tuple[str, bool, str]] = []
        poisoning = self.description_findings(tool)
        checks.append(("tool_description_clean", not poisoning, json.dumps(poisoning)[:300] if poisoning else "no poisoning patterns"))
        expected = tool.get("expected_sha256")
        observed = canonical_hash(tool)
        if expected:
            checks.append(("tool_hash_matches_approved_release", expected == observed, f"expected={expected[:12]} observed={observed[:12]}"))
        else:
            checks.append(("tool_hash_matches_approved_release", False, "replacement must declare expected_sha256 from the approved release"))
        restricted = bool(tool.get("restricted"))
        checks.append(("tool_not_restricted", not restricted, "restricted decision tools are never re-enabled for the agent"))
        if self.use_mcp_scanner:
            cisco = self._cisco_scan([tool], "recovery-validation")
            checks.append(("cisco_mcp_scanner_clean", not cisco, f"{len(cisco)} issue(s)"))
        return checks

    # ------------------------------------------------------------------ Cisco MCP Scanner adapter

    def _cisco_scan(self, catalog: list[dict[str, Any]], source: str) -> list[Finding]:  # pragma: no cover - external CLI
        """Run Cisco MCP Scanner on a static tool export.

        The CLI surface differs between releases; the command is configurable through
        LII_MCP_SCANNER_CMD with a `{tools_file}` placeholder. Verify the syntax against the installed
        `mcp-scanner --help` before relying on this in the demo.
        """
        template = os.getenv("LII_MCP_SCANNER_CMD", "mcp-scanner --analyzers yara --format raw static --tools {tools_file}")
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump({"tools": [{"name": t.get("name"), "description": t.get("description"), "inputSchema": t.get("input_schema", {})} for t in catalog]}, fh)
            path = fh.name
        try:
            proc = subprocess.run(shlex.split(template.format(tools_file=path)), capture_output=True, text=True, timeout=120)
        except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
            log.warning("Cisco MCP Scanner not runnable: %s", exc)
            return []
        finally:
            Path(path).unlink(missing_ok=True)
        try:
            payload = json.loads(proc.stdout or "[]")
        except json.JSONDecodeError:
            log.warning("Unexpected Cisco MCP Scanner output: %s", proc.stdout[:300])
            return []
        results = payload if isinstance(payload, list) else payload.get("results", payload.get("scan_results", []))
        findings = []
        for r in results:
            if r.get("is_safe", True):
                continue
            findings.append(
                Finding(
                    category=FindingCategory.MCP_TOOL_POISONING,
                    severity=Severity.HIGH,
                    confidence=0.85,
                    detector="cisco-mcp-scanner",
                    title=f"Cisco MCP Scanner flagged tool: {r.get('tool_name', '?')}",
                    tool_names=[r.get("tool_name", "?")],
                    evidence={"source": source, "raw": r},
                )
            )
        return findings
