#!/usr/bin/env python3
"""MediShield LLM Gateway — start the LiteLLM proxy as a CAI Application.

Binds the Cloudera app port (same rules as the other apps) and loads config.yaml from
this app's folder. config.yaml registers usage_logger.py as a callback, so that folder
must be the working dir and on sys.path.

PBJ Workbench runs this inside a kernel where ``__file__`` is NOT defined and the working
dir is /home/cdsw, so we locate the app folder by searching for config.yaml rather than
relative to this file. Mirrors llm-gateway-ui/start.py.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

_DIR_NAME = "llm-gateway"
_MARKER = "config.yaml"
_CALLBACK = "usage_logger.py"


def _is_app_dir(path: Path) -> bool:
    # config.yaml alone is too common (other apps, project root); the callback file is ours.
    return (path / _MARKER).is_file() and (path / _CALLBACK).is_file()


def _find_app_dir() -> Path:
    # 1. Next to this file, when __file__ exists (normal `python start.py`).
    try:
        here = Path(__file__).resolve().parent
        if _is_app_dir(here):
            return here
    except NameError:
        pass

    # 2. Known locations (PBJ kernel: __file__ undefined, cwd is /home/cdsw).
    candidates: list[Path] = []
    override = os.getenv("LLM_GATEWAY_DIR", "").strip()
    if override:
        candidates.append(Path(override).expanduser())
    project = os.getenv("CDSW_PROJECT", "").strip()
    if project:
        candidates.append(Path(f"/home/cdsw/{project}/{_DIR_NAME}"))
        candidates.append(Path(f"/home/cdsw/{project}/cai-applications/{_DIR_NAME}"))
    cwd = Path.cwd()
    candidates.extend(
        [
            cwd / _DIR_NAME,
            cwd / "cai-applications" / _DIR_NAME,
            Path(f"/home/cdsw/{_DIR_NAME}"),
            Path(f"/home/cdsw/cai-applications/{_DIR_NAME}"),
            cwd,
            Path("/home/cdsw"),
        ]
    )
    for path in candidates:
        if _is_app_dir(path):
            return path

    # 3. Last resort: search the project tree for llm-gateway/config.yaml.
    roots = {Path(f"/home/cdsw/{project}") if project else None, Path("/home/cdsw"), cwd} - {None}
    # Shallow patterns only: rglob walks every model and venv file under /home/cdsw (NFS).
    for root in roots:
        for pattern in (f"{_DIR_NAME}/{_MARKER}", f"*/{_DIR_NAME}/{_MARKER}", f"*/*/{_DIR_NAME}/{_MARKER}"):
            for found in root.glob(pattern):
                if _is_app_dir(found.parent):
                    return found.parent

    raise FileNotFoundError(
        f"Could not locate {_DIR_NAME}/{_MARKER}. Set LLM_GATEWAY_DIR to the folder that "
        f"contains {_MARKER}, {_CALLBACK} and requirements.txt."
    )


def _ensure_litellm(app_dir: Path) -> None:
    """Import litellm's proxy; if missing (cdsw-build.sh did not run), pip install once.

    Without this, a runtime that skipped the build hook exits non-zero on the proxy import
    ("Engine exited with status ...") with only a ModuleNotFoundError in the log.
    """
    # Check the proxy's own dependencies too: importing litellm.proxy.proxy_cli alone succeeds
    # even when apscheduler (needed by proxy_server) is missing.
    try:
        import apscheduler  # noqa: F401
        import litellm.proxy.proxy_cli  # noqa: F401
        return
    except Exception:
        pass

    req = app_dir / "requirements.txt"
    print(f"litellm not found — installing from {req} (one-time).", flush=True)
    cmd = (
        [sys.executable, "-m", "pip", "install", "-r", str(req)]
        if req.is_file()
        else [sys.executable, "-m", "pip", "install", "litellm[proxy]>=1.53.0"]
    )
    try:
        subprocess.check_call(cmd)
    except subprocess.CalledProcessError as exc:
        print(
            "ERROR: could not install litellm[proxy]. Add cdsw-build.sh to this app "
            f"or install the dependency in the runtime. ({exc})",
            file=sys.stderr,
        )
        raise


def _port() -> int:
    for var in ("LLM_GATEWAY_PORT", "CDSW_READONLY_PORT", "CDSW_APP_PORT"):
        val = os.getenv(var, "").strip()
        if val:
            return int(val)
    return 8090


def main() -> None:
    print("MediShield LLM Gateway start.py v3 (locates llm-gateway/, self-installs litellm)", flush=True)
    app_dir = _find_app_dir()
    os.chdir(app_dir)
    sys.path.insert(0, str(app_dir))  # so "usage_logger" imports for the callback

    _ensure_litellm(app_dir)

    config = app_dir / _MARKER
    host = os.getenv("CDSW_APP_HOST", "127.0.0.1")
    port = _port()

    if not os.getenv("LITELLM_MASTER_KEY"):
        print("WARN: LITELLM_MASTER_KEY not set — set it as a project env var before deploying.")
    elif not os.getenv("LITELLM_MASTER_KEY", "").startswith("sk-"):
        print("WARN: LITELLM_MASTER_KEY must start with 'sk-' or LiteLLM will refuse to start.")
    if not os.getenv("GEMINI_API_KEY"):
        print("WARN: GEMINI_API_KEY not set — the backend model will fail to authenticate.")

    print(f"MediShield LLM Gateway starting on {host}:{port}")
    print(f"  app dir: {app_dir}")
    print(f"  config : {config}")
    print(f"  usage  : {os.getenv('LLM_GATEWAY_USAGE_LOG', '/home/cdsw/llm-gateway/usage_log.jsonl')}")

    # Run the LiteLLM proxy as its own process. Calling run_server() here fails inside CAI's
    # notebook-style runtime, which already has an asyncio event loop running
    # ("asyncio.run() cannot be called from a running event loop").
    # Prefer the user install (~/.local/bin, full litellm[proxy] deps) over the app runtime's
    # own litellm, which can be missing proxy dependencies such as apscheduler.
    user_bin = Path.home() / ".local" / "bin" / "litellm"
    litellm_bin = str(user_bin) if user_bin.is_file() else (shutil.which("litellm") or str(user_bin))
    cmd = [
        litellm_bin,
        "--config", str(config),
        "--host", host,
        "--port", str(port),
        "--num_workers", "1",
    ]
    sys.exit(subprocess.call(cmd, cwd=str(app_dir)))


if __name__ == "__main__":
    main()
