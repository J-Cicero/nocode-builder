#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
COMPOSE_FILE="$ROOT_DIR/infra/docker-compose.v1.yml"
BUILD_OVERRIDE="$ROOT_DIR/tests/acceptance/export.build-override.yml"
GATEWAY_URL="${GATEWAY_URL:-http://127.0.0.1:8000}"
NOCODE_URL="${NOCODE_URL:-http://127.0.0.1:8002}"

export DOCKER_BUILDKIT=0
export COMPOSE_DOCKER_CLI_BUILD=0

TMP_WORK="$(mktemp -d)"
EXPORT_PROJ="lot8_exp_$$"
cleanup() {
  if [[ -d "$TMP_WORK/run_ecomm" ]]; then
    (cd "$TMP_WORK/run_ecomm" && docker compose -p "$EXPORT_PROJ" down -v >/dev/null 2>&1 || true)
  fi
  rm -rf "$TMP_WORK"
}
trap cleanup EXIT

docker compose -f "$COMPOSE_FILE" up -d --build --wait >/dev/null

# a, b-static, e, f (avec redémarrage réel de svc-nocode-core), g, h, i
python3 "$ROOT_DIR/tests/acceptance/lot8_verify.py" \
  --gateway-url "$GATEWAY_URL" \
  --nocode-url "$NOCODE_URL" \
  --work-dir "$TMP_WORK" \
  --bash-bin bash \
  --restart-cmd "docker compose -f '$COMPOSE_FILE' restart svc-nocode-core && docker compose -f '$COMPOSE_FILE' up -d --no-deps --wait svc-nocode-core >/dev/null"

# b (docker compose config) & c (exécution réelle du projet exporté)
mkdir -p "$TMP_WORK/run_ecomm"
python3 -c 'import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])' "$TMP_WORK/e-commerce.zip" "$TMP_WORK/run_ecomm"

cd "$TMP_WORK/run_ecomm"
if SECRET_KEY="" POSTGRES_PASSWORD="p" docker compose config >/dev/null 2>&1; then
  echo "[lot8:b] FAIL: docker compose config a accepté SECRET_KEY vide"
  exit 1
fi
if SECRET_KEY="a1234567890123456789012345678901" POSTGRES_PASSWORD="" docker compose config >/dev/null 2>&1; then
  echo "[lot8:b] FAIL: docker compose config a accepté POSTGRES_PASSWORD vide"
  exit 1
fi

API_PORT="$("$ROOT_DIR/tests/acceptance/lot8_verify.py" --help >/dev/null 2>&1; python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); p=s.getsockname()[1]; s.close(); print(p)')"
WEB_PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); p=s.getsockname()[1]; s.close(); print(p)')"
cat > .env <<EOF
POSTGRES_USER=appuser
POSTGRES_PASSWORD=StrongLot8DbPassword2026
POSTGRES_DB=app_db
SECRET_KEY=StrongLot8JwtSecretKeyAtLeast32CharactersLong
ACCESS_TOKEN_MINUTES=60
API_PORT=$API_PORT
WEB_PORT=$WEB_PORT
API_PUBLIC_URL=http://127.0.0.1:$API_PORT
EOF

docker compose -p "$EXPORT_PROJ" -f docker-compose.yml -f "$BUILD_OVERRIDE" up -d --build --wait
curl -sf "http://127.0.0.1:${API_PORT}/health" | grep -q '"status":"ok"'
curl -sf "http://127.0.0.1:${WEB_PORT}/" | grep -q '<div id="root">'
curl -sf "http://127.0.0.1:${WEB_PORT}/config.json" | grep -q "http://127.0.0.1:${API_PORT}"

docker compose -p "$EXPORT_PROJ" restart
for _ in $(seq 1 20); do
  curl -sf "http://127.0.0.1:${API_PORT}/health" >/dev/null && break
  sleep 1
done

docker compose -p "$EXPORT_PROJ" down
docker compose -p "$EXPORT_PROJ" -f docker-compose.yml -f "$BUILD_OVERRIDE" up -d --wait
docker compose -p "$EXPORT_PROJ" down -v
echo "[lot8:c] Exécution réelle docker compose (up, health, web+config.json, restart, down/up, down -v) | PASS"

# j. static_checks.sh
bash "$ROOT_DIR/tests/acceptance/static_checks.sh"
echo "=== RESULTAT LOT 8: 100% PASS ==="
