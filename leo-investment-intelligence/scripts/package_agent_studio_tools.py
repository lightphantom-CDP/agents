"""Zip each Agent Studio tool folder together with the shared lii_client.py.

    python3 scripts/package_agent_studio_tools.py
"""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "agent-studio" / "tools"
DIST = ROOT / "agent-studio" / "dist"


def main() -> None:
    DIST.mkdir(parents=True, exist_ok=True)
    shared = TOOLS / "lii_client.py"
    for folder in sorted(p for p in TOOLS.iterdir() if (p / "tool.py").exists()):
        target = DIST / f"{folder.name}.zip"
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
            for name in ("tool.py", "requirements.txt"):
                zf.write(folder / name, f"{folder.name}/{name}")
            zf.write(shared, f"{folder.name}/lii_client.py")
        print(f"wrote {target.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
