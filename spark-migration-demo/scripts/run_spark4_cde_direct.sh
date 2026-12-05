#!/usr/bin/env bash
# Wrapper: see run_spark4_cde_direct.py
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VENV="$ROOT/spark-migration-demo/.cdevenv"
TOOL_REQ="$ROOT/spark-migration-demo/agent-tools/deploy_and_run_cde_job/requirements.txt"
if [[ ! -x "$VENV/bin/python" ]]; then
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install -q -r "$TOOL_REQ"
fi
exec "$VENV/bin/python" "$ROOT/spark-migration-demo/scripts/run_spark4_cde_direct.py"
