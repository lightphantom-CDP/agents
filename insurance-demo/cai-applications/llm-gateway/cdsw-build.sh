#!/usr/bin/env bash
# CAI Application build hook — runs before the app starts. Installs the LiteLLM proxy.
set -euo pipefail

PY="${PYTHON:-python3}"
DIR="$(cd "$(dirname "$0")" && pwd)"

echo "[llm-gateway] Installing dependencies..."
"$PY" -m pip install --upgrade pip
"$PY" -m pip install -r "$DIR/requirements.txt"
echo "[llm-gateway] Build complete."
