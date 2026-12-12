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

if ! command -v node >/dev/null 2>&1; then
  echo "FAIL: node introuvable sur l'hôte"
  exit 1
fi
if ! command -v npm >/dev/null 2>&1; then
  echo "FAIL: npm introuvable sur l'hôte"
  exit 1
fi

echo "=== LOT 10 — PORTAL-USER NETTOYAGE, COUCHE API UNIQUE ET AUDIT AST ==="
bash "$ROOT_DIR/tests/acceptance/static_checks.sh"
"$PY_BIN" "$ROOT_DIR/tests/acceptance/lot10_verify.py"
echo "=== LOT 10 COMPLETE ==="
