#!/usr/bin/env bash
set -euo pipefail
PY="${PYTHON:-python3}"
DIR="$(cd "$(dirname "$0")" && pwd)"
"$PY" -m pip install -r "$DIR/requirements.txt"