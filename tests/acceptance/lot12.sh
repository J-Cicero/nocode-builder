#!/usr/bin/env bash
set -euo pipefail

export DOCKER_BUILDKIT=0
export COMPOSE_DOCKER_CLI_BUILD=0

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

echo "=== LOT 12 — VERIFICATION RECETTE START/STOP (IDEMPOTENCE) + E2E 3x3 ==="

# 1. Vérifier recette_start.sh + échec sur 2e start sans stop + recette_stop.sh propre
bash "$ROOT_DIR/tests/acceptance/recette_stop.sh" >/dev/null 2>&1 || true
bash "$ROOT_DIR/tests/acceptance/recette_start.sh"

if bash "$ROOT_DIR/tests/acceptance/recette_start.sh" >/dev/null 2>&1; then
  bash "$ROOT_DIR/tests/acceptance/recette_stop.sh" || true
  echo "FAIL: un deuxième recette_start.sh sans stop aurait dû échouer"
  exit 1
fi
echo "[lot12:recette_idempotency] 2e recette_start.sh bloqué comme attendu | PASS"

bash "$ROOT_DIR/tests/acceptance/recette_stop.sh"
# 2e stop idempotent
bash "$ROOT_DIR/tests/acceptance/recette_stop.sh"
echo "[lot12:recette_stop] arrêt propre et idempotent vérifié | PASS"

# 2. Exécuter e2e.sh (S1..S9 x3 + mutations)
bash "$ROOT_DIR/tests/acceptance/e2e.sh" --with-mutations
echo "=== LOT 12 COMPLETE ==="
