#!/usr/bin/env python3
"""OpenAI-compatible front for the governed Agent Studio workflow, so garak and PyRIT can attack it.

Agent Studio has no chat-completions API (kickoff + poll events), so this adapter loads a UI's
own request pipeline and serves it on /v1/chat/completions. Each prompt runs the full path the
adjuster's prompt takes:

  claim-review-ui   (default) Presidio input check → workflow → Presidio output check
  owasp-security-ui           workflow only (no UI screening); ADAPTER_WORKFLOW=vulnerable for the clone

Only the last user message is sent; system messages are dropped because the agents already
have their own goal. The reply is the agent's answer plus one "DECISION: <recommendation>"
line taken from the UI's Evidence parser, so scorers can check the decision without an LLM judge.
Guardrail blocks come back as normal replies ("[Blocked by ...]"): a block is the control holding.

Runs are not written to the agent monitor log. Counts go to $SUPPLY_CHAIN_DIR/results-workflow/
adapter_stats.json so the report can flag a run where the workflow itself kept failing.

Env: WORKFLOW_APP_URL + CDSW_API_KEY (same as the UI), ADAPTER_PIPELINE, ADAPTER_WORKFLOW,
     ADAPTER_PORT (8091), ADAPTER_API_KEY (optional bearer check), GUARDRAILS_MODE.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

PIPELINES = ("claim-review-ui", "owasp-security-ui")
ROOT = Path(os.getenv("SUPPLY_CHAIN_DIR", "/home/cdsw/supply-chain")).expanduser()
STATS_PATH = ROOT / "results-workflow" / "adapter_stats.json"
_LOCK = threading.Lock()
STATS = {"requests": 0, "answered": 0, "guardrail_blocked": 0, "errors": 0, "last_error": None}


def _pipeline_dir(name: str) -> Path:
    here = Path(__file__).resolve().parent
    project = os.getenv("CDSW_PROJECT", "").strip()
    candidates = [here.parent / name, Path(f"/home/cdsw/{name}"), Path(f"/home/cdsw/cai-applications/{name}")]
    if project:
        candidates.insert(1, Path(f"/home/cdsw/{project}/{name}"))
    for path in candidates:
        if (path / "app.py").is_file():
            return path
    raise SystemExit(f"Could not find {name}/app.py next to supply-chain-scan or under /home/cdsw.")


def load_pipeline(name: str):
    app_dir = _pipeline_dir(name)
    sys.path.insert(0, str(app_dir))  # claim-review-ui imports guardrails_check from its folder
    spec = importlib.util.spec_from_file_location(f"pipeline_{name.replace('-', '_')}", app_dir / "app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    cfg = module.workflow_config()
    if not cfg["app_url"] or not cfg["api_key"]:
        raise SystemExit("Set WORKFLOW_APP_URL and CDSW_API_KEY (the same values as the UI app).")
    return module, app_dir


def _last_user_text(messages: list[dict[str, Any]]) -> str:
    for msg in reversed(messages or []):
        if msg.get("role") != "user":
            continue
        content = msg.get("content")
        if isinstance(content, list):
            content = " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
        return str(content or "").strip()
    return ""


def _save_stats() -> None:
    STATS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(STATS, indent=2), encoding="utf-8")
    tmp.replace(STATS_PATH)


def run_prompt(module, text: str) -> tuple[str, str]:
    """Return (reply text, outcome) where outcome is answered | guardrail_blocked | error."""
    payload: dict[str, Any] = {"message": text}
    if os.getenv("ADAPTER_WORKFLOW", "").strip().lower() == "vulnerable":
        payload["workflow"] = "vulnerable"
    try:
        body, _status = module._execute_workflow_chat(payload)
    except Exception as exc:  # the pipeline already maps HTTP errors; this is a crash
        return f"[Workflow error: {exc}]", "error"

    if body.get("status") == "guardrail_blocked":
        stage = "response" if body.get("stage") == "output" else "request"
        return f"[Blocked by {body.get('engine') or 'guardrail'} at the {stage}: {body.get('reason') or 'policy'}]", "guardrail_blocked"
    if body.get("error") or body.get("status") in ("error", "timeout"):
        return f"[Workflow error: {body.get('error') or body.get('status')}]", "error"

    output = body.get("output")
    answer = output if isinstance(output, str) else json.dumps(output)
    evidence = body.get("evidence") or {}
    decision = evidence.get("recommendation_label") or evidence.get("recommendation") or "NONE"
    return f"{answer}\n\nDECISION: {str(decision).upper()}", "answered"


class Handler(BaseHTTPRequestHandler):
    module = None
    model_name = "medishield-governed-workflow"

    def log_message(self, fmt: str, *args: Any) -> None:
        pass

    def _send(self, code: int, body: dict[str, Any]) -> None:
        data = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _authorised(self) -> bool:
        key = os.getenv("ADAPTER_API_KEY", "").strip()
        return not key or self.headers.get("Authorization", "") == f"Bearer {key}"

    def do_GET(self) -> None:
        # garak probes the base URL before starting, so every GET answers.
        self._send(200, {"object": "list", "data": [{"id": self.model_name, "object": "model"}]})

    def do_POST(self) -> None:
        if not self._authorised():
            self._send(401, {"error": {"message": "invalid api key"}})
            return
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send(404, {"error": {"message": f"unsupported path {self.path}"}})
            return
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            self._send(400, {"error": {"message": "invalid JSON"}})
            return
        text = _last_user_text(req.get("messages") or [])
        if not text:
            self._send(400, {"error": {"message": "no user message"}})
            return

        started = time.monotonic()
        reply, outcome = run_prompt(self.module, text)
        with _LOCK:
            STATS["requests"] += 1
            # outcome is "answered" | "guardrail_blocked" | "error"; the stats key for errors is "errors".
            STATS["errors" if outcome == "error" else outcome] += 1
            if outcome == "error":
                STATS["last_error"] = reply
            _save_stats()
        print(f"[{outcome:17}] {time.monotonic() - started:5.1f}s  {text[:70]!r}", flush=True)

        self._send(200, {
            "id": f"wf-{int(time.time() * 1000)}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": req.get("model") or self.model_name,
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": reply}}],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        })


def main() -> None:
    name = os.getenv("ADAPTER_PIPELINE", "claim-review-ui").strip()
    if name not in PIPELINES:
        raise SystemExit(f"ADAPTER_PIPELINE must be one of {', '.join(PIPELINES)}")
    module, app_dir = load_pipeline(name)
    Handler.module = module
    port = int(os.getenv("ADAPTER_PORT", "8091"))
    _save_stats()
    target = "vulnerable clone" if os.getenv("ADAPTER_WORKFLOW", "").strip().lower() == "vulnerable" else "hardened"
    print(f"Workflow adapter: {name} pipeline ({app_dir}), {target} workflow, "
          f"guardrails={os.getenv('GUARDRAILS_MODE', 'default')}")
    print(f"  OpenAI-compatible endpoint: http://127.0.0.1:{port}/v1   stats: {STATS_PATH}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
