#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
COMPOSE_FILE="$ROOT_DIR/infra/docker-compose.v1.yml"
GATEWAY_URL="${GATEWAY_URL:-http://127.0.0.1:8000}"

export DOCKER_BUILDKIT=0

TMP_WORK="$(mktemp -d)"
PG_CONT=""
cleanup() {
  if [[ -n "$PG_CONT" ]]; then
    docker rm -f "$PG_CONT" >/dev/null 2>&1 || true
  fi
  rm -rf "$TMP_WORK"
}
trap cleanup EXIT

# Vérification prérequis pip / PyPI sur l'hôte (jamais SKIP silencieux)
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
if ! "$PYTHON_BIN" -m pip --version >/dev/null 2>&1; then
  echo "FAIL: pip introuvable sur l'hôte"
  exit 1
fi
if ! "$PYTHON_BIN" -c "import urllib.request; urllib.request.urlopen('https://pypi.org/simple/', timeout=10)" >/dev/null 2>&1; then
  echo "FAIL: PyPI injoignable depuis l'hôte"
  exit 1
fi

# Démarrage de la stack V1
docker compose -f "$COMPOSE_FILE" up -d --build --wait >/dev/null

# Postgres dédié sur port libre 127.0.0.1 (image déjà présente en local, supprimé en fin de test)
PG_PORT="$("$PYTHON_BIN" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); p=s.getsockname()[1]; s.close(); print(p)')"
PG_CONT="lot6_exported_pg_$$"
PG_PASS="lot6_ephemeral_pg_pass"
docker run -d --name "$PG_CONT" \
  -e POSTGRES_USER=postgres \
  -e POSTGRES_PASSWORD="$PG_PASS" \
  -e POSTGRES_DB=postgres \
  -p "127.0.0.1:${PG_PORT}:5432" \
  postgres:15-alpine >/dev/null

for _ in $(seq 1 30); do
  if docker exec "$PG_CONT" pg_isready -U postgres >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

# Venv léger pour le harnais (asyncpg)
HARNESS_VENV="$TMP_WORK/harness_venv"
"$PYTHON_BIN" -m venv "$HARNESS_VENV"
"$HARNESS_VENV/bin/python" -m pip install -q asyncpg

# a..j : vérification complète des backends exportés
"$HARNESS_VENV/bin/python" "$ROOT_DIR/tests/acceptance/lot6_verify.py" \
  --gateway-url "$GATEWAY_URL" \
  --pg-host 127.0.0.1 \
  --pg-port "$PG_PORT" \
  --pg-user postgres \
  --pg-pass "$PG_PASS" \
  --work-dir "$TMP_WORK/work" \
  --python-bin "$PYTHON_BIN"

# k. static_checks.sh (inclut les 3 nouveaux contrôles Lot 6)
bash "$ROOT_DIR/tests/acceptance/static_checks.sh"

# l. Non-régression lots 4, 4b, 5
bash "$ROOT_DIR/tests/acceptance/lot4.sh"
bash "$ROOT_DIR/tests/acceptance/lot4b.sh"
bash "$ROOT_DIR/tests/acceptance/lot5.sh"

echo "=== RESULTAT LOT 6: 100% PASS ==="
