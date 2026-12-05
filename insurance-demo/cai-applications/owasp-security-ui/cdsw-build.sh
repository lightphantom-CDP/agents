#!/usr/bin/env bash
# CAI Application build hook — runs before the app starts.
set -euo pipefail

PY="${PYTHON:-python3}"
DIR="$(cd "$(dirname "$0")" && pwd)"

echo "[owasp-security-ui] Installing dependencies..."
"$PY" -m pip install --upgrade pip
"$PY" -m pip install -r "$DIR/requirements.txt"
echo "[owasp-security-ui] Build complete."