#!/usr/bin/env python3
"""MediShield LLM Gateway dashboard — entry point for PBJ Workbench.

PBJ runs this inside a kernel where ``__file__`` is NOT defined, so locate app.py by
search instead of relative to this file. Mirrors agent-monitor-ui/start.py.
"""

import os
import runpy
from pathlib import Path

_APP_NAME = "app.py"
_DIR_NAME = "llm-gateway-ui"


def _find_app() -> Path:
    try:
        here = Path(__file__).resolve().parent
        if (here / _APP_NAME).is_file():
            return here / _APP_NAME
    except NameError:
        pass

    candidates: list[Path] = []
    override = os.getenv("LLM_GATEWAY_UI_DIR", "").strip()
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
        ]
    )
    for path in candidates:
        if (path / _APP_NAME).is_file():
            return path / _APP_NAME

    for root in ({Path(f"/home/cdsw/{project}") if project else None, Path("/home/cdsw"), cwd} - {None}):
        for found in root.rglob(f"{_DIR_NAME}/{_APP_NAME}"):
            return found

    raise FileNotFoundError(
        f"Could not locate {_DIR_NAME}/{_APP_NAME}. Set LLM_GATEWAY_UI_DIR to the folder "
        f"containing {_APP_NAME}, or run app.py directly as the application Script."
    )


runpy.run_path(str(_find_app()), run_name="__main__")
