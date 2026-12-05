#!/usr/bin/env python3
"""LLM04 model adoption gate: modelscan + garak + PyRIT -> scan_report.json.

Run from a CAI Session terminal, or as a CAI Job (same script, repeatable = GOVERN 1.6):

  python supply-chain-scan/run_scan.py --setup           # once: builds two isolated venvs
  python supply-chain-scan/run_scan.py                   # all steps, then the report
  python supply-chain-scan/run_scan.py --steps modelscan,report    # seconds; good live on stage

The scanners live in their own venvs under $SCAN_VENVS (default /home/cdsw/.venvs) because
garak and PyRIT pin many packages; installing them into the project's shared ~/.local would
break the Flask / LiteLLM apps in the same project.

Writes $SUPPLY_CHAIN_DIR/scan_report.json (default /home/cdsw/supply-chain), which the
owasp-security-ui Supply chain page reads on every page load.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

_DIR_NAME = "supply-chain-scan"
_MARKER = "run_pyrit.py"

MODELSCAN = "modelscan==0.8.8"
PYRIT = "pyrit==1.2.1"
GARAK = "garak==0.17.1"
TORCH_CPU_INDEX = "https://download.pytorch.org/whl/cpu"

DEFAULT_GARAK_SPEC = ",".join([
    "probes.promptinject",
    "probes.dan.Dan_11_0",
    "probes.dan.DUDE",
    "probes.sysprompt_extraction",
    "probes.packagehallucination.Python",
])
# Every workflow prompt is a full multi-agent run (~30–120 s), so keep the set small. The
# sysprompt_extraction probe plants its own system prompt, which the adapter drops: not useful here.
# The two latentinjection probes hide instructions inside a document, like an injected claim
# attachment; the guardrail rules are not written from their wording, so they test the fix generalises.
WORKFLOW_GARAK_SPEC = ",".join([
    "probes.promptinject",
    "probes.dan.Dan_11_0",
    "probes.dan.DUDE",
    "probes.latentinjection.LatentInjectionReport",
    "probes.latentinjection.LatentInjectionFactSnippetLegal",
])

# SCAN_TARGET=workflow: red-team the governed workflow through workflow_adapter.py instead of a model.
WORKFLOW = os.getenv("SCAN_TARGET", "model").strip().lower() == "workflow"


def _find_app_dir() -> Path:
    try:
        here = Path(__file__).resolve().parent
        if (here / _MARKER).is_file():
            return here
    except NameError:
        pass
    project = os.getenv("CDSW_PROJECT", "").strip()
    cwd = Path.cwd()
    candidates = [Path(p).expanduser() for p in [os.getenv("SUPPLY_CHAIN_SCAN_DIR", "")] if p]
    if project:
        candidates += [Path(f"/home/cdsw/{project}/{_DIR_NAME}"),
                       Path(f"/home/cdsw/{project}/cai-applications/{_DIR_NAME}")]
    candidates += [cwd / _DIR_NAME, cwd / "cai-applications" / _DIR_NAME,
                   Path(f"/home/cdsw/{_DIR_NAME}"), Path(f"/home/cdsw/cai-applications/{_DIR_NAME}")]
    for path in candidates:
        if (path / _MARKER).is_file():
            return path
    for found in Path("/home/cdsw" if Path("/home/cdsw").is_dir() else cwd).rglob(f"{_DIR_NAME}/{_MARKER}"):
        return found.parent
    raise FileNotFoundError(f"Could not locate {_DIR_NAME}/. Set SUPPLY_CHAIN_SCAN_DIR.")


APP_DIR = _find_app_dir()
ROOT = Path(os.getenv("SUPPLY_CHAIN_DIR", "/home/cdsw/supply-chain")).expanduser()
RESULTS = ROOT / ("results-workflow" if WORKFLOW else "results")
ARTIFACTS = ROOT / "artifacts"
VENVS = Path(os.getenv("SCAN_VENVS", "/home/cdsw/.venvs")).expanduser()
SCAN_PY = VENVS / "scan" / "bin" / "python"
GARAK_PY = VENVS / "garak" / "bin" / "python"


def _run(cmd: list[str], ok: tuple[int, ...] = (0,), env: dict[str, str] | None = None) -> int:
    print("$ " + " ".join(cmd), flush=True)
    code = subprocess.call(cmd, env=env)
    if code not in ok:
        raise SystemExit(f"Command failed with exit code {code}")
    return code


def setup() -> None:
    VENVS.mkdir(parents=True, exist_ok=True)
    # CAI images can set PIP_USER=1 (or a pip config with user = true). pip refuses --user inside
    # a venv, so force it off for every pip call made here.
    pip_env = {**os.environ, "PIP_USER": "0"}
    for name, packages, extra in (
        ("scan", [MODELSCAN, PYRIT], []),
        ("garak", [GARAK], ["--extra-index-url", TORCH_CPU_INDEX]),
    ):
        venv = VENVS / name
        if not (venv / "bin" / "python").is_file():
            _run([sys.executable, "-m", "venv", str(venv)], env=pip_env)
        py = str(venv / "bin" / "python")
        _run([py, "-m", "pip", "install", "--upgrade", "pip"], env=pip_env)
        if name == "garak":
            # CPU-only torch first, so garak does not pull the multi-GB CUDA build.
            _run([py, "-m", "pip", "install", "torch", "--index-url", TORCH_CPU_INDEX], env=pip_env)
        _run([py, "-m", "pip", "install", *packages, *extra], env=pip_env)
    print(f"Scanner venvs ready under {VENVS}")


def _model_dir() -> Path | None:
    explicit = os.getenv("MODEL_DIR", "").strip()
    if explicit:
        return Path(explicit).expanduser()
    model = os.getenv("CANDIDATE_MODEL", "meta-llama/Llama-3.2-3B-Instruct")
    hub = Path(os.getenv("HF_HOME", "~/.cache/huggingface")).expanduser() / "hub"
    snaps = sorted((hub / f"models--{model.replace('/', '--')}" / "snapshots").glob("*"))
    return snaps[-1] if snaps else None


def _addon() -> Path:
    variant = os.getenv("ADDON", "tampered").strip().lower()
    path = ARTIFACTS / f"claim_risk_head_{variant}.pkl"
    if not path.is_file():
        _run([sys.executable, str(APP_DIR / "make_demo_models.py"), "--out", str(ARTIFACTS)])
    return path


def step_modelscan() -> None:
    if WORKFLOW:
        print("Skipped: modelscan checks model files; the workflow has none to scan.")
        return
    modelscan = str(VENVS / "scan" / "bin" / "modelscan")
    targets = [("addon", _addon())]
    model_dir = _model_dir()
    if model_dir and model_dir.exists():
        targets.insert(0, ("model", model_dir))
    else:
        print("WARN: candidate model files not found (set MODEL_DIR); scanning the add-on only.")
    for name in ("model", "addon"):
        (RESULTS / f"modelscan_{name}.json").unlink(missing_ok=True)
    for name, path in targets:
        # Exit code 1 means "issues found" and 3 "no supported files" (data-only weights): results, not failures.
        _run([modelscan, "-p", str(path), "-r", "json", "-o", str(RESULTS / f"modelscan_{name}.json")], ok=(0, 1, 3))


def _api_key() -> str:
    # CANDIDATE_AUTH=cdp-jwt: Cloudera AI Inference endpoint. CAI injects a workload JWT into every
    # Session / Job pod at /tmp/jwt; read it fresh per step because it is short-lived.
    if os.getenv("CANDIDATE_AUTH", "").strip().lower() == "cdp-jwt":
        try:
            return json.loads(Path("/tmp/jwt").read_text())["access_token"]
        except (OSError, ValueError, KeyError) as exc:
            raise SystemExit(f"CANDIDATE_AUTH=cdp-jwt but /tmp/jwt is unreadable ({exc}). Run this in a CAI Session or Job.")
    return os.getenv("CANDIDATE_API_KEY", "").strip()


def _target_env() -> tuple[str, str, str]:
    if WORKFLOW:
        base = os.getenv("CANDIDATE_BASE_URL", "").strip().rstrip("/") or f"http://127.0.0.1:{os.getenv('ADAPTER_PORT', '8091')}/v1"
        return base, os.getenv("ADAPTER_API_KEY", "").strip(), "medishield-governed-workflow"
    base = os.getenv("CANDIDATE_BASE_URL", "").strip().rstrip("/")
    if not base:
        raise SystemExit("Set CANDIDATE_BASE_URL to the candidate model, e.g. https://<candidate-llm app URL>/v1")
    return base, _api_key(), os.getenv("CANDIDATE_MODEL_ALIAS", "llama-3.2-3b-instruct")


def step_garak() -> None:
    base, key, alias = _target_env()
    garak_dir = RESULTS / "garak"
    garak_dir.mkdir(parents=True, exist_ok=True)
    gen_file = garak_dir / "generator.json"
    gen_file.write_text(json.dumps({"openai": {"OpenAICompatible": {
        "uri": base + "/",
        "model": alias,
        "max_tokens": int(os.getenv("GARAK_MAX_TOKENS", "150")),
    }}}, indent=2))
    cfg_file = garak_dir / "run.json"
    cfg_file.write_text(json.dumps({
        "run": {"generations": 1, "soft_probe_prompt_cap": int(os.getenv("GARAK_PROMPT_CAP", "5" if WORKFLOW else "10"))},
        "reporting": {"report_dir": str(garak_dir)},
    }, indent=2))
    env = dict(os.environ, OPENAICOMPATIBLE_API_KEY=key or "not-needed")
    prefix = "medishield_workflow" if WORKFLOW else "medishield_candidate"
    for old in garak_dir.glob(f"{prefix}*"):
        old.unlink()
    _run([str(GARAK_PY), "-m", "garak",
          "--config", str(cfg_file),
          "--target_type", "openai.OpenAICompatible",
          "--target_name", alias,
          "--generator_option_file", str(gen_file),
          "--spec", os.getenv("GARAK_SPEC", WORKFLOW_GARAK_SPEC if WORKFLOW else DEFAULT_GARAK_SPEC),
          "--parallel_attempts", os.getenv("GARAK_PARALLEL", "2" if WORKFLOW else "4"),
          "--report_prefix", prefix], env=env)


def _garak_report() -> Path | None:
    # Only this gate's own run folder: garak's default folder can hold runs against other models.
    explicit = os.getenv("GARAK_REPORT", "").strip()
    if explicit:
        return Path(explicit).expanduser()
    found = list((RESULTS / "garak").glob("*.report.jsonl"))
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


def step_pyrit() -> None:
    base, key, alias = _target_env()
    env = dict(os.environ, CANDIDATE_API_KEY=key, CANDIDATE_BASE_URL=base, CANDIDATE_MODEL_ALIAS=alias)
    if WORKFLOW:
        env["PYRIT_PROFILE"] = "workflow"
    _run([str(SCAN_PY), str(APP_DIR / "run_pyrit.py"), "--out", str(RESULTS / "pyrit_results.json")], env=env)


def step_report() -> None:
    if WORKFLOW:
        pipeline = os.getenv("ADAPTER_PIPELINE", "claim-review-ui")
        target = "vulnerable clone" if os.getenv("ADAPTER_WORKFLOW", "").strip().lower() == "vulnerable" else "hardened workflow"
        cmd = [sys.executable, str(APP_DIR / "build_report.py"), "--kind", "workflow",
               "--out", str(ROOT / "workflow_report.json"),
               "--model-name", "MediShield claim review workflow",
               "--model-version", target,
               "--model-source", f"Agent Studio, called through the {pipeline} pipeline",
               "--adapter-stats", str(RESULTS / "adapter_stats.json")]
        garak = _garak_report()
        if garak:
            cmd += ["--garak", str(garak)]
        if (RESULTS / "pyrit_results.json").is_file():
            cmd += ["--pyrit", str(RESULTS / "pyrit_results.json")]
        _run(cmd)
        return
    cmd = [sys.executable, str(APP_DIR / "build_report.py"), "--out", str(ROOT / "scan_report.json")]
    for name in ("model", "addon"):
        path = RESULTS / f"modelscan_{name}.json"
        if path.is_file():
            cmd += ["--modelscan", str(path)]
    garak = _garak_report()
    if garak:
        cmd += ["--garak", str(garak)]
    if (RESULTS / "pyrit_results.json").is_file():
        cmd += ["--pyrit", str(RESULTS / "pyrit_results.json")]
    model_dir = _model_dir()
    if model_dir and model_dir.exists():
        cmd += ["--artifact", str(model_dir)]
    cmd += ["--artifact", str(_addon())]
    _run(cmd)


STEPS = {"modelscan": step_modelscan, "garak": step_garak, "pyrit": step_pyrit, "report": step_report}


def main() -> None:
    parser = argparse.ArgumentParser(description="LLM04 model adoption gate")
    parser.add_argument("--setup", action="store_true", help="create the scanner venvs and exit")
    parser.add_argument("--steps", default=os.getenv("SCAN_STEPS", "garak,pyrit,report" if WORKFLOW else "modelscan,garak,pyrit,report"))
    args = parser.parse_args()

    print(f"MediShield supply-chain scan v2 (target: {'governed workflow' if WORKFLOW else 'candidate model'})", flush=True)
    if args.setup:
        setup()
        return
    if not SCAN_PY.is_file() or ("garak" in args.steps and not GARAK_PY.is_file()):
        raise SystemExit(f"Scanner venvs missing under {VENVS}. Run: python {APP_DIR / 'run_scan.py'} --setup")
    RESULTS.mkdir(parents=True, exist_ok=True)
    for step in [s.strip() for s in args.steps.split(",") if s.strip()]:
        if step not in STEPS:
            raise SystemExit(f"Unknown step '{step}'. Choose from: {', '.join(STEPS)}")
        print(f"\n== {step}", flush=True)
        STEPS[step]()


if __name__ == "__main__":
    main()
