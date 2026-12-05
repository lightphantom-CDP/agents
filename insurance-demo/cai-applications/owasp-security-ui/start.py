#!/usr/bin/env python3
"""OWASP Attack & Defense lab — entry point for PBJ Workbench.

PBJ runs this inside a kernel where ``__file__`` is NOT defined, so we locate
app.py by search instead of relative to this file.
"""

import os
import runpy
from pathlib import Path

_APP_NAME = "app.py"
_DIR_NAME = "owasp-security-ui"


def _find_app() -> Path:
    # 1) Normal case: run as a real file (standard editor).
    try:
        here = Path(__file__).resolve().parent
        if (here / _APP_NAME).is_file():
            return here / _APP_NAME
    except NameError:
        pass

    # 2) PBJ Workbench / no __file__: search known locations for app.py.
    candidates: list[Path] = []
    override = os.getenv("OWASP_SECURITY_UI_DIR", "").strip()
    if override:
        candidates.append(Path(override).expanduser())
    project = os.getenv("CDSW_PROJECT", "").strip()
    if project:
        candidates.append(Path(f"/home/cdsw/{project}/{_DIR_NAME}"))
        candidates.append(Path(f"/home/cdsw/{project}/cai-applications/{_DIR_NAME}"))
        candidates.append(Path(f"/home/cdsw/{project}"))
    cwd = Path.cwd()
    candidates.extend(
        [
            cwd / _DIR_NAME,
            cwd / "cai-applications" / _DIR_NAME,
            cwd,
            Path(f"/home/cdsw/{_DIR_NAME}"),
            Path(f"/home/cdsw/cai-applications/{_DIR_NAME}"),
            Path("/home/cdsw"),
        ]
    )
    for path in candidates:
        if (path / _APP_NAME).is_file():
            return path / _APP_NAME

    # 3) Last resort: walk the project tree for the UI's app.py.
    # Shallow patterns only: rglob walks every model and venv file under /home/cdsw (NFS), which
    # can take minutes on every restart. Set OWASP_SECURITY_UI_DIR to skip the search entirely.
    for root in ({Path(f"/home/cdsw/{project}") if project else None, Path("/home/cdsw"), cwd} - {None}):
        for pattern in (f"{_DIR_NAME}/{_APP_NAME}", f"*/{_DIR_NAME}/{_APP_NAME}", f"*/*/{_DIR_NAME}/{_APP_NAME}"):
            for found in root.glob(pattern):
                return found

    raise FileNotFoundError(
        f"Could not locate {_DIR_NAME}/{_APP_NAME}. Set OWASP_SECURITY_UI_DIR to the "
        f"folder containing {_APP_NAME}, or run app.py directly as the application Script."
    )


runpy.run_path(str(_find_app()), run_name="__main__")
