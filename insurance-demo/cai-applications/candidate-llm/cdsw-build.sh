#!/usr/bin/env bash
# CAI Application build hook — installs the serving engine before the app starts.
# start.py picks the pinned vLLM CPU wheel that matches this runtime's glibc.
set -euo pipefail

PY="${PYTHON:-python3}"
DIR="$(cd "$(dirname "$0")" && pwd)"

echo "[candidate-llm] Installing engine (${CANDIDATE_ENGINE:-vllm})..."
"$PY" -m pip install --upgrade pip
"$PY" "$DIR/start.py" --install-only
echo "[candidate-llm] Build complete."
