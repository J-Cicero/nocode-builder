#!/usr/bin/env bash
set -euo pipefail

export DOCKER_BUILDKIT=0
export COMPOSE_DOCKER_CLI_BUILD=0

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PY_BIN="python3"
if [[ -x "$ROOT_DIR/.venv/Scripts/python.exe" ]]; then
  PY_BIN="$ROOT_DIR/.venv/Scripts/python.exe"
elif [[ -x "$ROOT_DIR/.venv/bin/python" ]]; then
  PY_BIN="$ROOT_DIR/.venv/bin/python"
fi

echo "=== LOT 9 — SCENARIO PRESSING DE L'ETOILE ==="
"$PY_BIN" "$ROOT_DIR/tests/acceptance/pressing_verify.py"
