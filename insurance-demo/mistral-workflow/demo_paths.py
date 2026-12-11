"""Load the demo's existing tool and guard modules so the Mistral crew reuses them unchanged."""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType

# insurance-demo/ (the folder holding agent/ and cai-applications/).
DEMO_ROOT = Path(os.getenv("MEDISHIELD_DEMO_ROOT") or Path(__file__).resolve().parents[1])


def load_module(name: str, relative_path: str) -> ModuleType:
    if name in sys.modules:
        return sys.modules[name]
    path = DEMO_ROOT / relative_path
    if not path.is_file():
        raise FileNotFoundError(f"{path} not found. Set MEDISHIELD_DEMO_ROOT to the insurance-demo folder.")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    # Pydantic resolves the tools' postponed annotations through sys.modules.
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module
