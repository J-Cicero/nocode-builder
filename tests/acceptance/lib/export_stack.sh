#!/usr/bin/env bash
# Bibliothèque partagée pour démarrer/arrêter une base Postgres dédiée et un venv hôte
# destinés à exécuter un backend exporté (Lots 6 & 7).

EXPORT_STACK_PG_CONT=""
EXPORT_STACK_PG_PORT=""
EXPORT_STACK_PG_PASS=""

export_stack_start_pg() {
  local python_bin="$1"
  EXPORT_STACK_PG_PORT="$("$python_bin" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); p=s.getsockname()[1]; s.close(); print(p)')"
  EXPORT_STACK_PG_CONT="enoc_exported_pg_$$"
  EXPORT_STACK_PG_PASS="enoc_ephemeral_pg_pass"

  docker run -d --name "$EXPORT_STACK_PG_CONT" \
    -e POSTGRES_USER=postgres \
    -e POSTGRES_PASSWORD="$EXPORT_STACK_PG_PASS" \
    -e POSTGRES_DB=postgres \
    -p "127.0.0.1:${EXPORT_STACK_PG_PORT}:5432" \
    postgres:15-alpine >/dev/null

  for _ in $(seq 1 30); do
    if docker exec "$EXPORT_STACK_PG_CONT" pg_isready -U postgres >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  echo "FAIL: Postgres dédié export_stack indisponible après 30s"
  return 1
}

export_stack_stop_pg() {
  if [[ -n "$EXPORT_STACK_PG_CONT" ]]; then
    docker rm -f "$EXPORT_STACK_PG_CONT" >/dev/null 2>&1 || true
    EXPORT_STACK_PG_CONT=""
  fi
}
