"""Contrôleur idempotent de la pile de recette (Lot 12 Partie 1.1).

Sous-commandes :
  - start        : démarre pile + fake-ai + portail, crée 2 comptes aléatoires, écrit recette_state.json.
                   Échoue avec un message clair si une session est déjà active.
  - stop         : arrête tous les processus, supprime bases temporaires et fichiers d'état (idempotent).
  - stop-nocode  : arrête uniquement svc-nocode-core (utilisé par S4).
  - start-nocode : redémarre svc-nocode-core avec la même configuration (utilisé par S4).
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pressing_verify import (  # noqa: E402
    NPM_BIN,
    PG_HOST,
    PG_PASS,
    PG_PORT,
    PG_USER,
    ROOT,
    VENV_PY,
    HttpClient,
    _create_db,
    _drop_db,
    _free_port,
    _wait_health,
)

OUT_DIR = ROOT / "tests" / "acceptance" / "out"
DEFAULT_STATE_FILE = OUT_DIR / "recette_state.json"
PORTAL_DIR = ROOT / "frontend" / "portal-user"


def _pid_alive(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True)
        return str(pid) in r.stdout
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _kill_pid(pid: int) -> None:
    if not pid or pid <= 0:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    else:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def _spawn_detached(cmd: list[str], cwd: Path, env: dict[str, str], log_file: Path) -> int:
    log_f = open(log_file, "a", encoding="utf-8")
    kwargs: dict = {
        "cwd": str(cwd),
        "env": env,
        "stdin": subprocess.DEVNULL,
        "stdout": log_f,
        "stderr": subprocess.STDOUT,
    }
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(cmd, **kwargs)
    return proc.pid


def cmd_start(state_file: Path, build_dir: Path | None, token_ttl_min: int) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if state_file.exists():
        try:
            existing = json.loads(state_file.read_text(encoding="utf-8"))
        except Exception:
            existing = {}
        live = [k for k, pid in existing.get("pids", {}).items() if _pid_alive(int(pid))]
        if live:
            print(
                f"ERREUR: une session de recette est déjà active (processus: {', '.join(live)}). "
                "Exécutez d'abord : bash tests/acceptance/recette_stop.sh",
                file=sys.stderr,
            )
            sys.exit(1)
        # État orphelin après arrêt brutal : nettoyage préalable
        cmd_stop(state_file, quiet=True)

    portal_build = build_dir or (PORTAL_DIR / "build")
    if not (portal_build / "index.html").is_file():
        print("Construction du build portal-user...", flush=True)
        subprocess.run([NPM_BIN, "run", "build"], cwd=str(PORTAL_DIR), check=True)

    run_id = secrets.token_hex(4)
    iam_db = f"recette_iam_{run_id}"
    nocode_db = f"recette_nc_{run_id}"
    secret_key = secrets.token_hex(32)
    shared_secret = secrets.token_hex(24)
    tmp_dir = Path(tempfile.mkdtemp(prefix=f"recette_{run_id}_"))
    logs_dir = tmp_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    _create_db(iam_db)
    _create_db(nocode_db)

    fake_ai_port = _free_port()
    iam_port = _free_port()
    nocode_port = _free_port()
    gw_port = _free_port()
    portal_port = _free_port()

    env_base = os.environ.copy()
    env_base["PYTHONUTF8"] = "1"
    env_base["SECRET_KEY"] = secret_key
    env_base["JWT_SECRET_KEY"] = secret_key
    env_base["PLATFORM_SHARED_SECRET"] = shared_secret

    fake_ai_pid = _spawn_detached(
        [str(VENV_PY), str(ROOT / "tests" / "acceptance" / "fake_ai.py"), "--host", "127.0.0.1", "--port", str(fake_ai_port)],
        ROOT,
        env_base,
        logs_dir / "fake_ai.log",
    )

    iam_env = env_base.copy()
    iam_env["DATABASE_URL"] = f"postgresql+asyncpg://{PG_USER}:{PG_PASS}@{PG_HOST}:{PG_PORT}/{iam_db}"
    iam_env["ACCESS_TOKEN_EXPIRE_MINUTES"] = str(token_ttl_min)
    iam_pid = _spawn_detached(
        [str(VENV_PY), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(iam_port)],
        ROOT / "backend" / "svc-iam",
        iam_env,
        logs_dir / "svc_iam.log",
    )

    nc_env = env_base.copy()
    nc_env["POSTGRES_HOST"] = PG_HOST
    nc_env["POSTGRES_PORT"] = str(PG_PORT)
    nc_env["POSTGRES_USER"] = PG_USER
    nc_env["POSTGRES_PASSWORD"] = PG_PASS
    nc_env["POSTGRES_DB"] = nocode_db
    nc_env["EXPORTS_STORAGE_DIR"] = str(tmp_dir / "exports")
    nc_env["PREVIEWS_STORAGE_DIR"] = str(tmp_dir / "previews")
    nc_env["AI_PROVIDER"] = "openai"
    nc_env["AI_MODEL"] = "fake-recette-model"
    nc_env["AI_API_KEY"] = "fake-key-lot12-recette"
    nc_env["AI_BASE_URL"] = f"http://127.0.0.1:{fake_ai_port}/v1"
    nc_env["AI_TIMEOUT_SECONDS"] = "15"
    nc_pid = _spawn_detached(
        [str(VENV_PY), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(nocode_port)],
        ROOT / "backend" / "svc-nocode-core",
        nc_env,
        logs_dir / "svc_nocode.log",
    )

    gw_env = env_base.copy()
    gw_env["IAM_UPSTREAM"] = f"http://127.0.0.1:{iam_port}"
    gw_env["NOCODE_UPSTREAM"] = f"http://127.0.0.1:{nocode_port}"
    gw_pid = _spawn_detached(
        [str(VENV_PY), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(gw_port)],
        ROOT / "backend" / "svc-api-gateway",
        gw_env,
        logs_dir / "svc_gw.log",
    )

    portal_pid = _spawn_detached(
        [
            str(VENV_PY),
            str(ROOT / "tests" / "acceptance" / "portal_proxy.py"),
            "--build-dir",
            str(portal_build),
            "--gateway-url",
            f"http://127.0.0.1:{gw_port}",
            "--nocode-url",
            f"http://127.0.0.1:{nocode_port}",
            "--port",
            str(portal_port),
        ],
        ROOT,
        env_base,
        logs_dir / "portal_proxy.log",
    )

    state = {
        "run_id": run_id,
        "tmp_dir": str(tmp_dir),
        "dbs": [iam_db, nocode_db],
        "secret_key": secret_key,
        "ports": {
            "fake_ai": fake_ai_port,
            "iam": iam_port,
            "nocode": nocode_port,
            "gateway": gw_port,
            "portal": portal_port,
        },
        "urls": {
            "portal": f"http://127.0.0.1:{portal_port}",
            "gateway": f"http://127.0.0.1:{gw_port}",
            "nocode": f"http://127.0.0.1:{nocode_port}",
            "iam": f"http://127.0.0.1:{iam_port}",
            "fake_ai": f"http://127.0.0.1:{fake_ai_port}",
        },
        "pids": {
            "fake_ai": fake_ai_pid,
            "iam": iam_pid,
            "nocode": nc_pid,
            "gateway": gw_pid,
            "portal": portal_pid,
        },
        "nocode_env": {
            "POSTGRES_HOST": PG_HOST,
            "POSTGRES_PORT": str(PG_PORT),
            "POSTGRES_USER": PG_USER,
            "POSTGRES_PASSWORD": PG_PASS,
            "POSTGRES_DB": nocode_db,
            "SECRET_KEY": secret_key,
            "JWT_SECRET_KEY": secret_key,
            "PLATFORM_SHARED_SECRET": shared_secret,
            "EXPORTS_STORAGE_DIR": str(tmp_dir / "exports"),
            "PREVIEWS_STORAGE_DIR": str(tmp_dir / "previews"),
            "AI_PROVIDER": "openai",
            "AI_MODEL": "fake-recette-model",
            "AI_API_KEY": "fake-key-lot12-recette",
            "AI_BASE_URL": f"http://127.0.0.1:{fake_ai_port}/v1",
            "AI_TIMEOUT_SECONDS": "15",
            "PYTHONUTF8": "1",
        },
        "accounts": {},
    }
    state_file.write_text(json.dumps(state, indent=2), encoding="utf-8")

    try:
        _wait_health(f"http://127.0.0.1:{fake_ai_port}/health", timeout=90.0)
        _wait_health(f"http://127.0.0.1:{iam_port}/health", timeout=90.0)
        _wait_health(f"http://127.0.0.1:{nocode_port}/health", timeout=90.0)
        _wait_health(f"http://127.0.0.1:{gw_port}/health", timeout=90.0)
        _wait_health(f"http://127.0.0.1:{portal_port}/", timeout=90.0)

        # Créer 2 comptes aléatoires
        gw = HttpClient(f"http://127.0.0.1:{gw_port}")
        for label in ("user_a", "user_b"):
            em = f"recette_{label}_{run_id}@example.com"
            pw = f"Recette!{secrets.token_hex(6)}"
            st, body, _ = gw.request(
                "POST",
                "/api/iam/auth/register",
                body={"email": em, "password": pw, "name": label.upper(), "surname": "Recette"},
            )
            assert st in (200, 201), f"Création compte {label} échouée: {st} {body}"
            state["accounts"][label] = {"email": em, "password": pw}

        state_file.write_text(json.dumps(state, indent=2), encoding="utf-8")
    except Exception:
        for lf in sorted(logs_dir.glob("*.log")):
            txt = lf.read_text(encoding="utf-8", errors="replace").strip()
            if txt:
                print(f"--- {lf.name} ---\n{txt[-1500:]}", file=sys.stderr)
        cmd_stop(state_file, quiet=True)
        raise

    print("=== RECETTE DEMARREE ===", flush=True)
    print(f"Portail   : {state['urls']['portal']}", flush=True)
    print(f"Gateway   : {state['urls']['gateway']}", flush=True)
    print(f"Fake AI   : {state['urls']['fake_ai']}", flush=True)
    print(f"Compte A  : {state['accounts']['user_a']['email']} / {state['accounts']['user_a']['password']}", flush=True)
    print(f"Compte B  : {state['accounts']['user_b']['email']} / {state['accounts']['user_b']['password']}", flush=True)
    print("Arrêt     : bash tests/acceptance/recette_stop.sh", flush=True)


def cmd_stop(state_file: Path, quiet: bool = False) -> None:
    if not state_file.exists():
        if not quiet:
            print("Aucune session de recette active (déjà arrêtée).")
        return
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except Exception:
        state = {}

    for pid in state.get("pids", {}).values():
        _kill_pid(int(pid))

    for db in state.get("dbs", []):
        _drop_db(db)

    tmp_dir = state.get("tmp_dir")
    if tmp_dir and Path(tmp_dir).exists():
        shutil.rmtree(tmp_dir, ignore_errors=True)

    try:
        state_file.unlink()
    except OSError:
        pass

    if not quiet:
        print("=== RECETTE ARRETEE (processus, bases et fichiers temporaires supprimés) ===", flush=True)


def cmd_stop_nocode(state_file: Path) -> None:
    state = json.loads(state_file.read_text(encoding="utf-8"))
    _kill_pid(int(state["pids"]["nocode"]))
    print("svc-nocode-core arrêté", flush=True)


def cmd_start_nocode(state_file: Path) -> None:
    state = json.loads(state_file.read_text(encoding="utf-8"))
    nc_port = int(state["ports"]["nocode"])
    nc_env = os.environ.copy()
    nc_env.update(state["nocode_env"])
    logs_dir = Path(state["tmp_dir"]) / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    new_pid = _spawn_detached(
        [str(VENV_PY), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(nc_port)],
        ROOT / "backend" / "svc-nocode-core",
        nc_env,
        logs_dir / "svc_nocode.log",
    )
    state["pids"]["nocode"] = new_pid
    state_file.write_text(json.dumps(state, indent=2), encoding="utf-8")
    _wait_health(f"http://127.0.0.1:{nc_port}/health")
    print(f"svc-nocode-core redémarré (pid={new_pid})", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["start", "stop", "stop-nocode", "start-nocode"])
    parser.add_argument("--state-file", default=str(DEFAULT_STATE_FILE))
    parser.add_argument("--build-dir", default="")
    parser.add_argument("--token-ttl-min", type=int, default=15)
    args = parser.parse_args()

    sf = Path(args.state_file)
    bd = Path(args.build_dir) if args.build_dir else None

    if args.action == "start":
        cmd_start(sf, bd, args.token_ttl_min)
    elif args.action == "stop":
        cmd_stop(sf)
    elif args.action == "stop-nocode":
        cmd_stop_nocode(sf)
    elif args.action == "start-nocode":
        cmd_start_nocode(sf)


if __name__ == "__main__":
    main()
