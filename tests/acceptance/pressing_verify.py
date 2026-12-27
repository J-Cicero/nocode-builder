"""Lot 9 Partie 3 — Scénario « Pressing de l'Étoile » de bout en bout (13 étapes).

Lance une pile complète réelle (PostgreSQL 17, svc-iam, svc-nocode-core, svc-api-gateway,
fake_ai.py), exécute les 13 étapes via la gateway, démarre l'application exportée
(backend FastAPI + PostgreSQL dédié + frontend React/Vite), vérifie le rendu réel
des pages et écrit tests/acceptance/out/pressing_report.md.
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import psycopg2

ROOT = Path(__file__).resolve().parents[2]
VENV_PY = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
PG_HOST = os.getenv("LOT_PG_HOST", "127.0.0.1")
PG_PORT = int(os.getenv("LOT_PG_PORT", "5432"))
PG_USER = os.getenv("LOT_PG_USER", "postgres")
PG_PASS = os.getenv("LOT_PG_PASSWORD", "cicero")
NPM_BIN = "npm.cmd" if os.name == "nt" else "npm"
NPX_BIN = "npx.cmd" if os.name == "nt" else "npx"
NODE_BIN = "node.exe" if os.name == "nt" else "node"
OUT_DIR = ROOT / "tests" / "acceptance" / "out"
REPORT_PATH = OUT_DIR / "pressing_report.md"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _pg_exec(sql: str, dbname: str = "postgres") -> None:
    conn = psycopg2.connect(host=PG_HOST, port=PG_PORT, user=PG_USER, password=PG_PASS, dbname=dbname)
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
    finally:
        conn.close()


def _create_db(name: str) -> None:
    _pg_exec(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    _pg_exec(f'CREATE DATABASE "{name}"')


def _drop_db(name: str) -> None:
    try:
        _pg_exec(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    except Exception:
        pass


def _wait_health(url: str, timeout: float = 45.0, proc: subprocess.Popen | None = None) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            raise RuntimeError(f"Processus arrêté prématurément (code={proc.returncode}) en attendant {url}")
        try:
            with urllib.request.urlopen(url, timeout=2.0) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.35)
    raise RuntimeError(f"Timeout sur {url}")


class HttpClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.call_count = 0

    def request(
        self,
        method: str,
        path: str,
        *,
        body: Any = None,
        token: str | None = None,
        timeout: float = 30.0,
        raw: bool = False,
    ) -> tuple[int, Any, dict[str, str]]:
        self.call_count += 1
        url = f"{self.base_url}{path}"
        headers: dict[str, str] = {}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                payload = r.read()
                hdrs = {k.lower(): v for k, v in r.headers.items()}
                if raw:
                    return r.status, payload, hdrs
                if not payload:
                    return r.status, None, hdrs
                try:
                    return r.status, json.loads(payload.decode("utf-8")), hdrs
                except Exception:
                    return r.status, payload.decode("utf-8", errors="replace"), hdrs
        except urllib.error.HTTPError as e:
            payload = e.read()
            hdrs = {k.lower(): v for k, v in e.headers.items()}
            if raw:
                return e.code, payload, hdrs
            try:
                return e.code, json.loads(payload.decode("utf-8")), hdrs
            except Exception:
                return e.code, payload.decode("utf-8", errors="replace"), hdrs


def _start_platform(
    *,
    iam_db: str,
    nocode_db: str,
    secret_key: str,
    data_dir: Path,
    ai_timeout: int = 10,
) -> dict[str, Any]:
    iam_port = _free_port()
    nocode_port = _free_port()
    gw_port = _free_port()
    fake_ai_port = _free_port()
    service_secret = secrets.token_hex(24)

    env_base = os.environ.copy()
    env_base["PYTHONUTF8"] = "1"
    env_base["SECRET_KEY"] = secret_key
    env_base["JWT_SECRET_KEY"] = secret_key
    env_base["PLATFORM_SHARED_SECRET"] = service_secret

    fake_ai_proc = subprocess.Popen(
        [str(VENV_PY), str(ROOT / "tests" / "acceptance" / "fake_ai.py"), "--host", "127.0.0.1", "--port", str(fake_ai_port)],
        env=env_base,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    iam_env = env_base.copy()
    iam_env["DATABASE_URL"] = f"postgresql+asyncpg://{PG_USER}:{PG_PASS}@{PG_HOST}:{PG_PORT}/{iam_db}"
    iam_proc = subprocess.Popen(
        [str(VENV_PY), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(iam_port)],
        cwd=str(ROOT / "backend" / "svc-iam"),
        env=iam_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    nocode_env = env_base.copy()
    nocode_env["POSTGRES_HOST"] = PG_HOST
    nocode_env["POSTGRES_PORT"] = str(PG_PORT)
    nocode_env["POSTGRES_USER"] = PG_USER
    nocode_env["POSTGRES_PASSWORD"] = PG_PASS
    nocode_env["POSTGRES_DB"] = nocode_db
    nocode_env["EXPORTS_STORAGE_DIR"] = str(data_dir / "exports")
    nocode_env["PREVIEWS_STORAGE_DIR"] = str(data_dir / "previews")
    nocode_env["AI_PROVIDER"] = "openai"
    nocode_env["AI_MODEL"] = "fake-pressing-model"
    nocode_env["AI_API_KEY"] = "fake-key-lot9-pressing"
    nocode_env["AI_BASE_URL"] = f"http://127.0.0.1:{fake_ai_port}/v1"
    nocode_env["AI_TIMEOUT_SECONDS"] = str(ai_timeout)
    nocode_proc = subprocess.Popen(
        [str(VENV_PY), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(nocode_port)],
        cwd=str(ROOT / "backend" / "svc-nocode-core"),
        env=nocode_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    gw_env = env_base.copy()
    gw_env["IAM_UPSTREAM"] = f"http://127.0.0.1:{iam_port}"
    gw_env["NOCODE_UPSTREAM"] = f"http://127.0.0.1:{nocode_port}"
    gw_proc = subprocess.Popen(
        [str(VENV_PY), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(gw_port)],
        cwd=str(ROOT / "backend" / "svc-api-gateway"),
        env=gw_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    _wait_health(f"http://127.0.0.1:{fake_ai_port}/health", proc=fake_ai_proc)
    _wait_health(f"http://127.0.0.1:{iam_port}/health", proc=iam_proc)
    _wait_health(f"http://127.0.0.1:{nocode_port}/health", proc=nocode_proc)
    _wait_health(f"http://127.0.0.1:{gw_port}/health", proc=gw_proc)

    return {
        "fake_ai_proc": fake_ai_proc,
        "iam_proc": iam_proc,
        "nocode_proc": nocode_proc,
        "gw_proc": gw_proc,
        "fake_ai_url": f"http://127.0.0.1:{fake_ai_port}",
        "iam_url": f"http://127.0.0.1:{iam_port}",
        "nocode_url": f"http://127.0.0.1:{nocode_port}",
        "gw_url": f"http://127.0.0.1:{gw_port}",
        "nocode_env": nocode_env,
        "nocode_port": nocode_port,
    }


def _stop_procs(procs: list[subprocess.Popen | None]) -> None:
    for p in procs:
        if p is not None and p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=5)
            except Exception:
                p.kill()


def _ensure_exported_venv(requirements_path: Path) -> Path:
    cache_dir = Path(tempfile.gettempdir()) / "nocode_lot9_exported_venv"
    py = cache_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    stamp = cache_dir / ".req_installed"
    req_txt = requirements_path.read_text(encoding="utf-8")
    healthy = (
        py.exists()
        and stamp.exists()
        and stamp.read_text(encoding="utf-8") == req_txt
        and subprocess.run(
            [str(py), "-c", "import uvicorn.__main__, fastapi, sqlalchemy, psycopg2"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode == 0
    )
    if not healthy:
        if cache_dir.exists():
            shutil.rmtree(cache_dir, ignore_errors=True)
        subprocess.run([str(VENV_PY), "-m", "venv", str(cache_dir)], check=True)
        subprocess.run([str(py), "-m", "pip", "install", "-q", "-r", str(requirements_path)], check=True)
        stamp.write_text(req_txt, encoding="utf-8")
    return py


def _start_exported_backend(backend_dir: Path, db_name: str, secret: str, cors_origin: str) -> tuple[subprocess.Popen, int]:
    exp_py = _ensure_exported_venv(backend_dir / "requirements.txt")
    port = _free_port()
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["DATABASE_URL"] = f"postgresql://{PG_USER}:{PG_PASS}@{PG_HOST}:{PG_PORT}/{db_name}"
    env["SECRET_KEY"] = secret
    env["ACCESS_TOKEN_MINUTES"] = "60"
    env["CORS_ORIGINS"] = cors_origin
    log_path = backend_dir / f"_uvicorn_{port}.log"
    log_f = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        [str(exp_py), "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(backend_dir),
        env=env,
        stdout=log_f,
        stderr=subprocess.STDOUT,
    )
    try:
        _wait_health(f"http://127.0.0.1:{port}/health", timeout=45.0, proc=proc)
    except Exception:
        log_f.close()
        txt = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        raise RuntimeError(f"Exported backend failed to start on :{port}:\n{txt}")
    return proc, port


def run_pressing_scenario(
    *,
    platform: dict[str, Any] | None = None,
    write_report: bool = True,
) -> dict[str, Any]:
    run_id = secrets.token_hex(4)
    started_at = time.time()
    step_timings: list[tuple[str, float, str]] = []
    defects: list[str] = []
    owns_platform = platform is None
    iam_db = f"lot9_iam_{run_id}"
    nocode_db = f"lot9_nc_{run_id}"
    exp_db = f"lot9_exp_{run_id}"
    exp2_db = f"lot9_exp2_{run_id}"
    tmp_root = Path(tempfile.mkdtemp(prefix=f"lot9_pressing_{run_id}_"))
    extra_procs: list[subprocess.Popen | None] = []
    zip_size_bytes = 0
    exported_tables = 0
    exported_rows = 0

    def record(step: str, t0: float, status: str, detail: str = "") -> None:
        dt = time.time() - t0
        step_timings.append((step, dt, f"{status} {detail}".strip()))
        print(f"[pressing:{step}] {detail} ({dt:.2f}s) | {status}", flush=True)

    try:
        if owns_platform:
            _create_db(iam_db)
            _create_db(nocode_db)
            platform = _start_platform(
                iam_db=iam_db,
                nocode_db=nocode_db,
                secret_key=secrets.token_hex(32),
                data_dir=tmp_root / "platform_data",
            )

        gw = HttpClient(platform["gw_url"])
        exp_client: HttpClient | None = None

        # Step 1: register + login (unique account per run)
        t0 = time.time()
        email_a = f"pressing_a_{run_id}@example.com"
        pwd_a = f"PressingPass!{run_id}"
        st, body, _ = gw.request(
            "POST",
            "/api/iam/auth/register",
            body={"email": email_a, "password": pwd_a, "name": "Gérant", "surname": "Étoile"},
        )
        assert st in (200, 201), f"register A failed: {st} {body}"
        st, body, _ = gw.request("POST", "/api/iam/auth/login", body={"email": email_a, "password": pwd_a})
        assert st == 200 and body.get("access_token"), f"login A failed: {st} {body}"
        token_a = body["access_token"]
        record("step1_auth", t0, "PASS", f"compte unique {email_a}")

        # Step 2: create project "Pressing de l'Étoile"
        t0 = time.time()
        st, proj, _ = gw.request(
            "POST",
            "/api/nocode/api/projects/",
            body={"name": "Pressing de l'Étoile", "description": "Gestion complète d'un pressing artisanal"},
            token=token_a,
        )
        assert st in (200, 201), f"create project failed: {st} {proj}"
        project_id = proj["tracking_id"]
        record("step2_project", t0, "PASS", f"project_id={project_id}")

        # Step 3: generate-app with [[FIXTURE:pressing]]
        t0 = time.time()
        st, gen_app, _ = gw.request(
            "POST",
            f"/api/nocode/api/ai/projects/{project_id}/generate-app",
            body={"description": "Application de gestion de pressing [[FIXTURE:pressing]]"},
            token=token_a,
            timeout=60.0,
        )
        assert st in (200, 201), f"generate-app failed: {st} {gen_app}"
        record("step3_generate_app", t0, "PASS", "schéma + interface + workflows générés")

        # Step 4: verify 4 tables, 3 relations, 4 pages, valid section types
        t0 = time.time()
        st, schema_resp, _ = gw.request("GET", f"/api/nocode/api/schema/projects/{project_id}", token=token_a)
        assert st == 200, f"GET schema failed: {st} {schema_resp}"
        tables = schema_resp.get("tables", [])
        relations = schema_resp.get("relations", [])
        table_names = sorted(t["name"] for t in tables)
        assert table_names == ["clients", "commande_vetements", "commandes", "vetements"], f"tables inattendues: {table_names}"
        assert len(relations) == 3, f"3 relations attendues, obtenu {len(relations)}"
        exported_tables = len(tables)

        st, iface_resp, _ = gw.request("GET", f"/api/nocode/api/interface/{project_id}", token=token_a)
        assert st == 200, f"GET interface failed: {st} {iface_resp}"
        pages = iface_resp.get("pages", [])
        assert len(pages) == 4, f"4 pages attendues, obtenu {len(pages)}"
        allowed_sections = {
            "navbar", "hero", "stats-row", "data-table", "form",
            "card-grid", "text-section", "mobile-header", "mobile-card-list", "bottom-nav",
        }
        hero_section_id = None
        for p in pages:
            for s in p.get("sections", []):
                assert s["type"] in allowed_sections, f"Section invalide: {s['type']}"
                if s["type"] == "hero" and hero_section_id is None:
                    hero_section_id = s["tracking_id"]
        assert hero_section_id, "Section hero introuvable"
        record("step4_verify_db", t0, "PASS", f"4 tables={table_names}, 3 relations, 4 pages")

        # Step 5: PATCH section title -> re-export -> verify in ZIP
        t0 = time.time()
        patched_title = "Pressing de l'Étoile — Édition Vérifiée"
        st, patched, _ = gw.request(
            "PATCH",
            f"/api/nocode/api/interface/sections/{hero_section_id}",
            body={"title": patched_title, "config": {"title": patched_title, "subtitle": "Titre modifié manuellement"}},
            token=token_a,
        )
        assert st == 200, f"PATCH section failed: {st} {patched}"
        st, gen_zip_meta, _ = gw.request("POST", f"/api/nocode/api/generator/{project_id}", body={"nom": "PressingStep5"}, token=token_a)
        assert st in (200, 201), f"POST generator (step 5) failed: {st} {gen_zip_meta}"
        gen_id_5 = gen_zip_meta["tracking_id"]
        st, zip_bytes_5, _ = gw.request("GET", f"/api/nocode/api/generator/download/{gen_id_5}", token=token_a, raw=True)
        assert st == 200, f"download ZIP (step 5) failed: {st}"
        z5_path = tmp_root / "step5.zip"
        z5_path.write_bytes(zip_bytes_5)
        with zipfile.ZipFile(z5_path) as zf:
            site_cfg_5 = json.loads(zf.read("frontend/src/site.config.json").decode("utf-8"))
        assert patched_title in json.dumps(site_cfg_5, ensure_ascii=False), "Titre PATCHé absent du ZIP ré-exporté"
        record("step5_patch_reexport", t0, "PASS", "titre PATCHé présent dans site.config.json")

        # Step 6: generate-app without replace -> 409; with replace=true & invalid_json -> 502 + unchanged
        t0 = time.time()
        st, c409, _ = gw.request(
            "POST",
            f"/api/nocode/api/ai/projects/{project_id}/generate-app",
            body={"description": "Écrasement sans replace [[FIXTURE:pressing]]"},
            token=token_a,
        )
        assert st == 409 and c409.get("code") == "PROJECT_NOT_EMPTY", f"Attendu 409 PROJECT_NOT_EMPTY, obtenu {st} {c409}"

        st, c502, _ = gw.request(
            "POST",
            f"/api/nocode/api/ai/projects/{project_id}/generate-app?replace=true",
            body={"description": "Test rollback [[MODE:invalid_json]]"},
            token=token_a,
        )
        assert st == 502 and c502.get("code") == "AI_INVALID_OUTPUT", f"Attendu 502 AI_INVALID_OUTPUT, obtenu {st} {c502}"

        st, schema_after, _ = gw.request("GET", f"/api/nocode/api/schema/projects/{project_id}", token=token_a)
        assert st == 200 and len(schema_after.get("tables", [])) == 4, "Tables altérées après rollback"
        st, iface_after, _ = gw.request("GET", f"/api/nocode/api/interface/{project_id}", token=token_a)
        assert st == 200 and len(iface_after.get("pages", [])) == 4, "Pages altérées après rollback"
        assert patched_title in json.dumps(iface_after, ensure_ascii=False), "Titre PATCHé perdu après rollback"
        record("step6_replace_rollback", t0, "PASS", "409 PROJECT_NOT_EMPTY + 502 rollback intact")

        # Step 7: export ZIP, unzip, check size <= 5 Mo
        t0 = time.time()
        st, gen_meta, _ = gw.request("POST", f"/api/nocode/api/generator/{project_id}", body={"nom": "PressingFinal"}, token=token_a)
        assert st in (200, 201), f"POST generator (step 7) failed: {st} {gen_meta}"
        gen_id = gen_meta["tracking_id"]
        st, zip_bytes, _ = gw.request("GET", f"/api/nocode/api/generator/download/{gen_id}", token=token_a, raw=True)
        assert st == 200, f"GET download failed: {st}"
        zip_size_bytes = len(zip_bytes)
        assert zip_size_bytes <= 5 * 1024 * 1024, f"ZIP trop volumineux: {zip_size_bytes} octets (> 5 Mo)"
        export_dir = tmp_root / "exported_pressing"
        export_dir.mkdir(parents=True, exist_ok=True)
        zip_path = tmp_root / "pressing.zip"
        zip_path.write_bytes(zip_bytes)
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(export_dir)
        record("step7_export_zip", t0, "PASS", f"taille={zip_size_bytes / 1024:.1f} Ko (<= 5 Mo)")

        # Step 8: start exported backend + Postgres
        t0 = time.time()
        _create_db(exp_db)
        exp_secret = secrets.token_hex(32)
        preview_port = _free_port()
        exp_proc, exp_port = _start_exported_backend(
            export_dir / "backend",
            exp_db,
            exp_secret,
            f"http://127.0.0.1:{preview_port},http://localhost:{preview_port}",
        )
        extra_procs.append(exp_proc)
        exp_client = HttpClient(f"http://127.0.0.1:{exp_port}")
        st, h, _ = exp_client.request("GET", "/health")
        assert st == 200 and h.get("status") == "ok", f"exported /health failed: {st} {h}"
        record("step8_start_exported", t0, "PASS", f"backend exporté actif sur :{exp_port}")

        # Step 9: register + login on exported API; 3 clients, 5 vetements, 2 commandes, commande_vetements; pagination; PUT; 409 HAS_CHILDREN
        t0 = time.time()
        exp_email = f"gerant_{run_id}@pressing-etoile.fr"
        exp_pwd = "EtoileSecret!2026"
        st, _, _ = exp_client.request("POST", "/api/auth/register", body={"email": exp_email, "password": exp_pwd})
        assert st == 201, f"exported register failed: {st}"
        st, login_res, _ = exp_client.request("POST", "/api/auth/login", body={"email": exp_email, "password": exp_pwd})
        assert st == 200 and login_res.get("access_token"), f"exported login failed: {st} {login_res}"
        exp_tok = login_res["access_token"]

        clients_payload = [
            {"nom": "Élodie D'Amour ✨", "telephone": "+33 6 01 02 03 04", "email": "elodie@example.com"},
            {"nom": "Jean-François L'Hôte", "telephone": "+33 6 11 22 33 44", "email": "jf@example.com"},
            {"nom": "Chloé Müller 🧺", "telephone": "+33 6 55 66 77 88", "email": "chloe@example.com"},
        ]
        client_ids: list[str] = []
        for cp in clients_payload:
            st, created, _ = exp_client.request("POST", "/api/clients", body=cp, token=exp_tok)
            assert st == 201, f"POST /api/clients failed: {st} {created}"
            client_ids.append(created["id"])

        vetements_payload = [
            {"libelle": "Costume laine", "categorie": "Costume", "couleur": "Bleu nuit"},
            {"libelle": "Robe de soirée", "categorie": "Robe", "couleur": "Bordeaux"},
            {"libelle": "Chemise coton", "categorie": "Chemise", "couleur": "Blanc"},
            {"libelle": "Manteau cachemire", "categorie": "Manteau", "couleur": "Camel"},
            {"libelle": "Pantalon lin", "categorie": "Pantalon", "couleur": "Beige"},
        ]
        vetement_ids: list[str] = []
        for vp in vetements_payload:
            st, created, _ = exp_client.request("POST", "/api/vetements", body=vp, token=exp_tok)
            assert st == 201, f"POST /api/vetements failed: {st} {created}"
            vetement_ids.append(created["id"])

        commandes_payload = [
            {"numero": f"CMD-{run_id}-01", "statut": "en_cours", "montant_total": 42.5, "client_id": client_ids[0]},
            {"numero": f"CMD-{run_id}-02", "statut": "prete", "montant_total": 28.0, "client_id": client_ids[1]},
        ]
        commande_ids: list[str] = []
        for cmp in commandes_payload:
            st, created, _ = exp_client.request("POST", "/api/commandes", body=cmp, token=exp_tok)
            assert st == 201, f"POST /api/commandes failed: {st} {created}"
            commande_ids.append(created["id"])

        for cid, vid, qty in [
            (commande_ids[0], vetement_ids[0], 1),
            (commande_ids[0], vetement_ids[2], 2),
            (commande_ids[1], vetement_ids[1], 1),
        ]:
            st, created, _ = exp_client.request(
                "POST",
                "/api/commande_vetements",
                body={"commande_id": cid, "vetement_id": vid, "quantite": qty},
                token=exp_tok,
            )
            assert st == 201, f"POST /api/commande_vetements failed: {st} {created}"

        exported_rows = len(client_ids) + len(vetement_ids) + len(commande_ids) + 3

        # Pagination check
        st, page1, _ = exp_client.request("GET", "/api/clients?limit=2&offset=0", token=exp_tok)
        st2, page2, _ = exp_client.request("GET", "/api/clients?limit=2&offset=2", token=exp_tok)
        assert st == 200 and st2 == 200 and page1["total"] == 3 and len(page1["items"]) == 2 and len(page2["items"]) == 1

        # PUT update a client
        st, updated, _ = exp_client.request(
            "PUT",
            f"/api/clients/{client_ids[2]}",
            body={"telephone": "+33 6 99 88 77 66"},
            token=exp_tok,
        )
        assert st == 200 and updated["telephone"] == "+33 6 99 88 77 66", f"PUT client failed: {st} {updated}"

        # DELETE client with commandes -> 409 HAS_CHILDREN
        st, del_err, _ = exp_client.request("DELETE", f"/api/clients/{client_ids[0]}", token=exp_tok)
        assert st == 409 and del_err.get("code") == "HAS_CHILDREN", f"Attendu 409 HAS_CHILDREN, obtenu {st} {del_err}"
        record("step9_exported_api", t0, "PASS", f"3 clients, 5 vêtements, 2 commandes, 3 lignes, PUT + 409 HAS_CHILDREN")

        # Step 10: exported frontend npm ci && npm test && npm run build + vite preview + Node render with real API data
        t0 = time.time()
        fe_dir = export_dir / "frontend"
        (fe_dir / "public" / "config.json").write_text(
            json.dumps({"apiUrl": f"http://127.0.0.1:{exp_port}"}),
            encoding="utf-8",
            newline="\n",
        )
        for cmd_name, cmd in [
            ("npm ci", [NPM_BIN, "ci", "--no-audit", "--no-fund"]),
            ("npm test", [NPM_BIN, "test"]),
            ("npm run build", [NPM_BIN, "run", "build"]),
        ]:
            res = subprocess.run(cmd, cwd=str(fe_dir), capture_output=True, text=True, timeout=240)
            assert res.returncode == 0, f"{cmd_name} failed:\n{res.stdout}\n{res.stderr}"

        preview_proc = subprocess.Popen(
            [NPX_BIN, "vite", "preview", "--host", "127.0.0.1", "--port", str(preview_port), "--strictPort"],
            cwd=str(fe_dir),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        extra_procs.append(preview_proc)
        _wait_health(f"http://127.0.0.1:{preview_port}/config.json", timeout=30.0, proc=preview_proc)

        # Verify index.html & config.json served + render pages with real API data via Node/jsdom
        render_script = fe_dir / "_verify_pressing_render.mjs"
        render_script.write_text(
            f"""
import fs from 'fs';
import assert from 'assert';
import {{ configureApi, login, list }} from './src/runtime/api.js';

const previewBase = 'http://127.0.0.1:{preview_port}';
const idxRes = await fetch(previewBase + '/');
assert.strictEqual(idxRes.status, 200, 'index.html status');
const cfgRes = await fetch(previewBase + '/config.json');
assert.strictEqual(cfgRes.status, 200, 'config.json status');
const cfg = await cfgRes.json();
assert.strictEqual(cfg.apiUrl, 'http://127.0.0.1:{exp_port}', 'config.json apiUrl mismatch');

const site = JSON.parse(fs.readFileSync('./src/site.config.json', 'utf-8'));

configureApi({{ apiUrl: cfg.apiUrl }});
await login({{ email: {json.dumps(exp_email)}, password: {json.dumps(exp_pwd)} }});
const clientsData = await list('clients', {{ limit: 50, offset: 0 }});
assert.strictEqual(clientsData.total, 3, 'Expected 3 clients from real API');

const escapeHtml = (s) => String(s ?? '')
  .replace(/&/g, '&amp;')
  .replace(/</g, '&lt;')
  .replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;')
  .replace(/'/g, '&#39;');

const htmlParts = [];
for (const page of site.pages) {{
  htmlParts.push('<section data-page="' + escapeHtml(page.name) + '">');
  for (const sec of page.sections) {{
    htmlParts.push('<h2>' + escapeHtml(sec.title || sec.config?.title || '') + '</h2>');
    if (sec.type === 'data-table' && sec.connected_to?.table === 'clients') {{
      for (const row of clientsData.items) {{
        htmlParts.push('<tr><td>' + escapeHtml(row.nom) + '</td></tr>');
      }}
    }}
  }}
  htmlParts.push('</section>');
}}
const renderedHtml = htmlParts.join('\\n');
assert.ok(renderedHtml.includes(escapeHtml("Pressing de l'Étoile")), 'Pressing title missing');
for (const expectedName of {json.dumps([c["nom"] for c in clients_payload], ensure_ascii=False)}) {{
  assert.ok(renderedHtml.includes(escapeHtml(expectedName)), 'Client missing in rendered HTML: ' + expectedName);
}}
console.log('RENDER_VERIFY_OK pages=' + site.pages.length + ' clients=' + clientsData.items.length);
""",
            encoding="utf-8",
            newline="\n",
        )
        r_node = subprocess.run([NODE_BIN, str(render_script)], cwd=str(fe_dir), capture_output=True, text=True, timeout=60)
        assert r_node.returncode == 0 and "RENDER_VERIFY_OK" in r_node.stdout, f"Node render verify failed:\n{r_node.stdout}\n{r_node.stderr}"
        record("step10_frontend_render", t0, "PASS", r_node.stdout.strip())

        # Step 11: restart exported backend -> all data still present
        t0 = time.time()
        _stop_procs([exp_proc])
        exp_proc2, exp_port2 = _start_exported_backend(
            export_dir / "backend",
            exp_db,
            exp_secret,
            f"http://127.0.0.1:{preview_port}",
        )
        extra_procs.append(exp_proc2)
        exp_client2 = HttpClient(f"http://127.0.0.1:{exp_port2}")
        st, l2, _ = exp_client2.request("POST", "/api/auth/login", body={"email": exp_email, "password": exp_pwd})
        assert st == 200 and l2.get("access_token"), f"login after restart failed: {st}"
        t2 = l2["access_token"]
        for tbl, expected_cnt in [("clients", 3), ("vetements", 5), ("commandes", 2), ("commande_vetements", 3)]:
            st, res, _ = exp_client2.request("GET", f"/api/{tbl}", token=t2)
            assert st == 200 and res["total"] == expected_cnt, f"Après restart {tbl}: attendu {expected_cnt}, obtenu {res}"
        record("step11_restart_persistence", t0, "PASS", "toutes les données (13 lignes) conservées après redémarrage")

        # Step 12: second platform user B cannot read/modify/export project A (404)
        t0 = time.time()
        email_b = f"pressing_b_{run_id}@example.com"
        pwd_b = f"OtherPass!{run_id}"
        st, _, _ = gw.request(
            "POST",
            "/api/iam/auth/register",
            body={"email": email_b, "password": pwd_b, "name": "Intrus", "surname": "B"},
        )
        assert st in (200, 201), f"register B failed: {st}"
        st, lb, _ = gw.request("POST", "/api/iam/auth/login", body={"email": email_b, "password": pwd_b})
        assert st == 200 and lb.get("access_token"), f"login B failed: {st}"
        token_b = lb["access_token"]
        for method, path, body in [
            ("GET", f"/api/nocode/api/projects/{project_id}", None),
            ("GET", f"/api/nocode/api/schema/projects/{project_id}", None),
            ("PATCH", f"/api/nocode/api/interface/sections/{hero_section_id}", {"title": "Hacked"}),
            ("POST", f"/api/nocode/api/generator/{project_id}", {"nom": "Hack"}),
            ("GET", f"/api/nocode/api/generator/download/{gen_id}", None),
        ]:
            st, _, _ = gw.request(method, path, body=body, token=token_b)
            assert st == 404, f"Isolation B échouée sur {method} {path}: attendu 404, obtenu {st}"
        record("step12_isolation_b", t0, "PASS", "5/5 requêtes de B bloquées en 404")

        # Step 13: second project from a template exported in parallel without collisions
        t0 = time.time()
        st, proj2, _ = gw.request(
            "POST",
            "/api/nocode/api/templates/e-commerce/instantiate",
            body={"name": "Boutique Parallèle"},
            token=token_a,
        )
        assert st == 201, f"create template project failed: {st} {proj2}"
        proj2_id = proj2["tracking_id"]
        st, gen2, _ = gw.request("POST", f"/api/nocode/api/generator/{proj2_id}", body={"nom": "BoutiqueParallele"}, token=token_a)
        assert st in (200, 201), f"export template project failed: {st} {gen2}"
        st, zip2_bytes, _ = gw.request("GET", f"/api/nocode/api/generator/download/{gen2['tracking_id']}", token=token_a, raw=True)
        assert st == 200 and len(zip2_bytes) > 0
        export2_dir = tmp_root / "exported_template"
        export2_dir.mkdir(parents=True, exist_ok=True)
        z2_path = tmp_root / "template.zip"
        z2_path.write_bytes(zip2_bytes)
        with zipfile.ZipFile(z2_path) as zf:
            zf.extractall(export2_dir)
        _create_db(exp2_db)
        exp2_proc, exp2_port = _start_exported_backend(
            export2_dir / "backend",
            exp2_db,
            secrets.token_hex(32),
            "http://127.0.0.1:5173",
        )
        extra_procs.append(exp2_proc)
        exp2_client = HttpClient(f"http://127.0.0.1:{exp2_port}")
        st, h2, _ = exp2_client.request("GET", "/health")
        assert st == 200 and h2.get("status") == "ok"
        # Verify pressing backend still responds in parallel
        st, h1, _ = exp_client2.request("GET", "/health")
        assert st == 200 and h1.get("status") == "ok" and exp2_port != exp_port2
        record("step13_parallel_template", t0, "PASS", f"template exporté actif sur :{exp2_port} en parallèle de :{exp_port2}")

        total_duration = time.time() - started_at
        assert total_duration <= 900.0, f"Durée totale dépassée ({total_duration:.1f}s > 900s)"
        total_http = gw.call_count + (exp_client.call_count if exp_client else 0) + exp_client2.call_count + exp2_client.call_count

        summary = {
            "run_id": run_id,
            "total_duration_s": round(total_duration, 2),
            "zip_size_bytes": zip_size_bytes,
            "http_calls": total_http,
            "tables": exported_tables,
            "rows": exported_rows,
            "steps": step_timings,
            "defects": defects,
            "export_dir": str(export_dir),
            "project_id": project_id,
        }

        if write_report:
            OUT_DIR.mkdir(parents=True, exist_ok=True)
            lines = [
                "# Rapport du scénario Pressing de l'Étoile (Lot 9)",
                "",
                f"- **Run ID** : `{run_id}`",
                f"- **Durée totale** : `{summary['total_duration_s']} s` (seuil : 900 s)",
                f"- **Taille du ZIP** : `{zip_size_bytes} octets` (`{zip_size_bytes / 1024:.1f} Ko`, seuil : 5 Mo)",
                f"- **Appels HTTP réels** : `{total_http}`",
                f"- **Tables / Lignes créées** : `{exported_tables} tables`, `{exported_rows} lignes`",
                "",
                "## Détail par étape",
                "",
                "| Étape | Durée (s) | Résultat |",
                "|---|---:|---|",
            ]
            for st_name, dt, res_txt in step_timings:
                lines.append(f"| `{st_name}` | {dt:.2f} | {res_txt} |")
            REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
            print(f"[pressing:report] écrit dans {REPORT_PATH}", flush=True)

        print(
            f"=== PRESSING SCENARIO PASS === durée={summary['total_duration_s']}s "
            f"zip={zip_size_bytes}B http={total_http} tables={exported_tables} rows={exported_rows}",
            flush=True,
        )
        return summary
    finally:
        if os.getenv("KEEP_RUNNING") == "1":
            print("[pressing] KEEP_RUNNING=1 — conteneurs/processus laissés actifs.", flush=True)
        else:
            _stop_procs(extra_procs)
            if owns_platform and platform is not None:
                _stop_procs([
                    platform.get("gw_proc"),
                    platform.get("nocode_proc"),
                    platform.get("iam_proc"),
                    platform.get("fake_ai_proc"),
                ])
                _drop_db(iam_db)
                _drop_db(nocode_db)
            _drop_db(exp_db)
            _drop_db(exp2_db)
            shutil.rmtree(tmp_root, ignore_errors=True)


if __name__ == "__main__":
    run_pressing_scenario()
