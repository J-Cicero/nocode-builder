#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
COMPOSE_FILE="$ROOT_DIR/infra/docker-compose.v1.yml"
GATEWAY_URL="${GATEWAY_URL:-http://127.0.0.1:8000}"

export DOCKER_BUILDKIT=0

# shellcheck source=lib/export_stack.sh
source "$ROOT_DIR/tests/acceptance/lib/export_stack.sh"

TMP_WORK="$(mktemp -d)"
cleanup() {
  export_stack_stop_pg
  rm -rf "$TMP_WORK"
}
trap cleanup EXIT

# Prérequis hôte (node >= 18, npm, python3/pip, PyPI & npm registry)
NODE_VER="$(node -v 2>/dev/null || true)"
NPM_VER="$(npm -v 2>/dev/null || true)"
if [[ -z "$NODE_VER" || -z "$NPM_VER" ]]; then
  echo "FAIL: node ou npm absent sur l'hôte"
  exit 1
fi
PYTHON_BIN=""
for cand in python3 python; do
  if "$cand" -c "import venv, urllib.request" >/dev/null 2>&1; then
    PYTHON_BIN="$cand"
    break
  fi
done
if [[ -z "$PYTHON_BIN" ]]; then
  echo "FAIL: python3 avec venv introuvable sur l'hôte"
  exit 1
fi

docker compose -f "$COMPOSE_FILE" up -d --build --wait >/dev/null
export_stack_start_pg "$PYTHON_BIN"

HARNESS_VENV="$TMP_WORK/harness_venv"
"$PYTHON_BIN" -m venv "$HARNESS_VENV"
"$HARNESS_VENV/bin/python" -m pip install -q asyncpg

# a..d & f : contrat réel api.js sous Node, build/test templates, warnings, mutations, vite preview
"$HARNESS_VENV/bin/python" "$ROOT_DIR/tests/acceptance/lot7_verify.py" \
  --gateway-url "$GATEWAY_URL" \
  --pg-host 127.0.0.1 \
  --pg-port "$EXPORT_STACK_PG_PORT" \
  --pg-user postgres \
  --pg-pass "$EXPORT_STACK_PG_PASS" \
  --work-dir "$TMP_WORK/work" \
  --python-bin "$PYTHON_BIN"

# e. static_checks.sh + non-régression lots 5 & 6
bash "$ROOT_DIR/tests/acceptance/static_checks.sh"
bash "$ROOT_DIR/tests/acceptance/lot5.sh"
bash "$ROOT_DIR/tests/acceptance/lot6.sh"

echo "=== RESULTAT LOT 7: 100% PASS ==="
