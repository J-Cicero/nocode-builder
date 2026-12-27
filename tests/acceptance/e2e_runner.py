"""Orchestrateur E2E Playwright (Lot 12 Partie 2) :
  - Vérifie Playwright + Chromium sur l'hôte (sinon FAIL explicite)
  - Démarre la pile réelle via recette_ctl.py + svc-iam TTL court (S3)
  - Exporte un projet template (e-commerce), démarre son backend FastAPI + frontend vite preview (S7/S8/S9)
  - Exécute Playwright S1..S9 avec --repeat-each=3 (ou --repeat-each N)
  - Optionnellement (--with-mutations) exécute les 2 mutations obligatoires (S2 et S7)
  - Nettoie intégralement processus, bases et fichiers temporaires dans finally
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pressing_verify import (  # noqa: E402
    NPM_BIN,
    NPX_BIN,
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
    _start_exported_backend,
    _stop_procs,
    _wait_health,
)

E2E_DIR = ROOT / "tests" / "e2e"
OUT_E2E = ROOT / "tests" / "acceptance" / "out" / "e2e"
RECETTE_CTL = ROOT / "tests" / "acceptance" / "recette_ctl.py"
PORTAL_DIR = ROOT / "frontend" / "portal-user"


def _check_playwright_ready() -> None:
    if not (E2E_DIR / "node_modules" / "@playwright" / "test").exists():
        print("FAIL: @playwright/test non installé dans tests/e2e/ (exécutez npm ci dans tests/e2e)", file=sys.stderr)
        sys.exit(1)
    r = subprocess.run(
        [
            "node",
            "-e",
            "import('@playwright/test').then(async ({chromium}) => { const p = chromium.executablePath(); const fs = await import('fs'); if (!p || !fs.existsSync(p)) { console.error('FAIL: Chromium introuvable:', p); process.exit(1); } console.log('CHROMIUM_OK:', p); })",
        ],
        cwd=str(E2E_DIR),
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        print(f"FAIL: Navigateur Playwright Chromium indisponible : {r.stderr or r.stdout}", file=sys.stderr)
        sys.exit(1)
    print(f"[e2e:browser] {r.stdout.strip()}", flush=True)


def _export_and_start_app(gw_url: str, email: str, password: str, tmp_root: Path, db_name: str):
    gw = HttpClient(gw_url)
    st, lbody, _ = gw.request("POST", "/api/iam/auth/login", body={"email": email, "password": password})
    assert st == 200 and lbody.get("access_token"), f"Login pour export S7 échoué: {st} {lbody}"
    tok = lbody["access_token"]

    st, proj, _ = gw.request(
        "POST",
        "/api/nocode/api/projects/",
        body={"name": "Pressing E2E S7", "description": "Pressing E2E"},
        token=tok,
    )
    assert st in (200, 201), f"Create project S7 échoué: {st} {proj}"
    pid = proj["tracking_id"]

    st, gen_app, _ = gw.request(
        "POST",
        f"/api/nocode/api/ai/projects/{pid}/generate-app",
        body={"description": "Application de gestion de pressing [[FIXTURE:pressing]]"},
        token=tok,
        timeout=60.0,
    )
    assert st in (200, 201), f"Generate-app pressing S7 échoué: {st} {gen_app}"

    st, gen, _ = gw.request("POST", f"/api/nocode/api/generator/{pid}", body={"nom": "PressingS7"}, token=tok)
    assert st in (200, 201), f"Generate S7 échoué: {st} {gen}"
    st, zbytes, _ = gw.request("GET", f"/api/nocode/api/generator/download/{gen['tracking_id']}", token=tok, raw=True)
    assert st == 200

    exp_dir = tmp_root / "exported_s7"
    exp_dir.mkdir(parents=True, exist_ok=True)
    zpath = tmp_root / "s7.zip"
    zpath.write_bytes(zbytes)
    with zipfile.ZipFile(zpath) as zf:
        zf.extractall(exp_dir)

    _create_db(db_name)
    web_port = _free_port()
    exp_secret = secrets.token_hex(32)
    cors_origins = f"http://127.0.0.1:{web_port},http://localhost:{web_port}"
    exp_proc, exp_port = _start_exported_backend(exp_dir / "backend", db_name, exp_secret, cors_origins)

    fe_dir = exp_dir / "frontend"
    (fe_dir / "public" / "config.json").write_text(
        json.dumps({"apiUrl": f"http://127.0.0.1:{exp_port}"}),
        encoding="utf-8",
        newline="\n",
    )
    subprocess.run([NPM_BIN, "ci", "--no-audit", "--no-fund"], cwd=str(fe_dir), check=True, capture_output=True, text=True, timeout=240)
    subprocess.run([NPM_BIN, "run", "build"], cwd=str(fe_dir), check=True, capture_output=True, text=True, timeout=240)

    web_proc = subprocess.Popen(
        [NPX_BIN, "vite", "preview", "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"],
        cwd=str(fe_dir),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    _wait_health(f"http://127.0.0.1:{web_port}/config.json", timeout=30.0, proc=web_proc)

    return {
        "exp_dir": exp_dir,
        "exp_proc": exp_proc,
        "exp_port": exp_port,
        "web_proc": web_proc,
        "web_port": web_port,
        "web_url": f"http://127.0.0.1:{web_port}",
        "api_url": f"http://127.0.0.1:{exp_port}",
        "exp_secret": exp_secret,
    }


def _run_mutations(state: dict, exported: dict, runtime_cfg: dict, tmp_root: Path) -> None:
    print("\n=== LOT 12 MUTATIONS E2E ===", flush=True)

    # Mutation 1 : supprimer la boîte de confirmation dans une copie du portail -> S2 doit ÉCHOUER
    mut_portal = tmp_root / "mut_portal"
    shutil.copytree(
        PORTAL_DIR,
        mut_portal,
        ignore=shutil.ignore_patterns("node_modules", "build"),
    )
    # Symlink / junction node_modules pour reconstruire vite sans réinstaller
    nm_src = PORTAL_DIR / "node_modules"
    nm_dst = mut_portal / "node_modules"
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(nm_dst), str(nm_src)], check=True, capture_output=True)
    else:
        os.symlink(nm_src, nm_dst)

    eh = mut_portal / "src" / "components" / "editor" / "EditorHeader.jsx"
    orig_eh = eh.read_text(encoding="utf-8")
    mut_eh = orig_eh.replace(
        "setRegenCounts(counts);\n    setIsRegenOpen(true);",
        "await aiApi.generateApp(projectId, { description: 'mutation-bypass' }, { replace: true });\n    setRegenCounts(counts);\n    setIsRegenOpen(true);",
        1,
    )
    assert mut_eh != orig_eh, "Impossible de muter EditorHeader.jsx"
    eh.write_text(mut_eh, encoding="utf-8", newline="\n")

    r_b = subprocess.run([NPM_BIN, "run", "build"], cwd=str(mut_portal), capture_output=True, text=True, timeout=240)
    assert r_b.returncode == 0, f"Build copie mutée portail échoué:\n{r_b.stderr}"

    mut_portal_port = _free_port()
    mut_proxy_proc = subprocess.Popen(
        [
            str(VENV_PY),
            str(ROOT / "tests" / "acceptance" / "portal_proxy.py"),
            "--build-dir",
            str(mut_portal / "build"),
            "--gateway-url",
            state["urls"]["gateway"],
            "--nocode-url",
            state["urls"]["nocode"],
            "--port",
            str(mut_portal_port),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        _wait_health(f"http://127.0.0.1:{mut_portal_port}/", proc=mut_proxy_proc)
        mut1_cfg = dict(runtime_cfg, portalUrl=f"http://127.0.0.1:{mut_portal_port}")
        mut1_cfg_path = tmp_root / "mut1_cfg.json"
        mut1_cfg_path.write_text(json.dumps(mut1_cfg), encoding="utf-8")
        env1 = os.environ.copy()
        env1["E2E_CONFIG_FILE"] = str(mut1_cfg_path)
        r_m1 = subprocess.run(
            [NPX_BIN, "playwright", "test", "specs/s2_description.spec.mjs", "--reporter=list"],
            cwd=str(E2E_DIR),
            env=env1,
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert r_m1.returncode != 0, f"Mutation 1 (suppression confirmation) aurait dû faire échouer S2 !\n{r_m1.stdout}"
        print("[lot12:mut1_s2_no_confirm] S2 échoue bien quand replace=true part sans confirmation | PASS", flush=True)
    finally:
        _stop_procs([mut_proxy_proc])
        if os.name == "nt" and nm_dst.exists():
            subprocess.run(["cmd", "/c", "rmdir", str(nm_dst)], capture_output=True)

    # Mutation 2 : en-tête CORS incorrect dans une copie du backend exporté -> S7 doit ÉCHOUER
    mut_exp_dir = tmp_root / "mut_exported_s7"
    shutil.copytree(exported["exp_dir"], mut_exp_dir, ignore=shutil.ignore_patterns("node_modules", "*.log"))
    mut_db = f"lot12_mut_s7_{secrets.token_hex(4)}"
    _create_db(mut_db)
    mut_web_port = _free_port()
    mut_backend_proc, mut_backend_port = _start_exported_backend(
        mut_exp_dir / "backend",
        mut_db,
        secrets.token_hex(32),
        "https://wrong-cors-origin.example",
    )
    mut_fe = mut_exp_dir / "frontend"
    cfg_payload = json.dumps({"apiUrl": f"http://127.0.0.1:{mut_backend_port}"})
    (mut_fe / "public" / "config.json").write_text(cfg_payload, encoding="utf-8", newline="\n")
    (mut_fe / "dist" / "config.json").write_text(cfg_payload, encoding="utf-8", newline="\n")
    # Copier node_modules symlink pour vite preview
    fe_nm_src = exported["exp_dir"] / "frontend" / "node_modules"
    fe_nm_dst = mut_fe / "node_modules"
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(fe_nm_dst), str(fe_nm_src)], check=True, capture_output=True)
    else:
        os.symlink(fe_nm_src, fe_nm_dst)

    mut_web_proc = subprocess.Popen(
        [NPX_BIN, "vite", "preview", "--host", "127.0.0.1", "--port", str(mut_web_port), "--strictPort"],
        cwd=str(mut_fe),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        _wait_health(f"http://127.0.0.1:{mut_web_port}/config.json", proc=mut_web_proc)
        mut2_cfg = dict(runtime_cfg, exportedWebUrl=f"http://127.0.0.1:{mut_web_port}")
        mut2_cfg_path = tmp_root / "mut2_cfg.json"
        mut2_cfg_path.write_text(json.dumps(mut2_cfg), encoding="utf-8")
        env2 = os.environ.copy()
        env2["E2E_CONFIG_FILE"] = str(mut2_cfg_path)
        r_m2 = subprocess.run(
            [NPX_BIN, "playwright", "test", "specs/s7_exported_app.spec.mjs", "--reporter=list"],
            cwd=str(E2E_DIR),
            env=env2,
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert r_m2.returncode != 0, f"Mutation 2 (CORS incorrect) aurait dû faire échouer S7 !\n{r_m2.stdout}"
        print("[lot12:mut2_s7_bad_cors] S7 échoue bien quand CORS backend exporté est incorrect | PASS", flush=True)
    finally:
        _stop_procs([mut_web_proc, mut_backend_proc])
        if os.name == "nt" and fe_nm_dst.exists():
            subprocess.run(["cmd", "/c", "rmdir", str(fe_nm_dst)], capture_output=True)
        _drop_db(mut_db)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat-each", type=int, default=3)
    parser.add_argument("--with-mutations", action="store_true")
    parser.add_argument("--spec", default="")
    args = parser.parse_args()

    _check_playwright_ready()
    OUT_E2E.mkdir(parents=True, exist_ok=True)
    state_file = OUT_E2E / "e2e_recette_state.json"
    tmp_root = Path(tempfile.mkdtemp(prefix="lot12_e2e_"))
    exp_db = f"lot12_exp_{secrets.token_hex(4)}"
    extra_procs: list[subprocess.Popen | None] = []

    # Clean any stale state first
    subprocess.run([str(VENV_PY), str(RECETTE_CTL), "stop", "--state-file", str(state_file)], check=False, capture_output=True)

    try:
        subprocess.run(
            [str(VENV_PY), str(RECETTE_CTL), "start", "--state-file", str(state_file)],
            check=True,
        )
        state = json.loads(state_file.read_text(encoding="utf-8"))

        # Démarrer un svc-iam TTL=0 min partageant la même DB + SECRET_KEY pour S3 (jeton réellement expiré)
        short_iam_port = _free_port()
        short_env = os.environ.copy()
        short_env["PYTHONUTF8"] = "1"
        short_env["SECRET_KEY"] = state["secret_key"]
        short_env["JWT_SECRET_KEY"] = state["secret_key"]
        short_env["DATABASE_URL"] = f"postgresql+asyncpg://{PG_USER}:{PG_PASS}@{PG_HOST}:{PG_PORT}/{state['dbs'][0]}"
        short_env["ACCESS_TOKEN_EXPIRE_MINUTES"] = "0"
        short_iam_proc = subprocess.Popen(
            [str(VENV_PY), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(short_iam_port)],
            cwd=str(ROOT / "backend" / "svc-iam"),
            env=short_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        extra_procs.append(short_iam_proc)
        _wait_health(f"http://127.0.0.1:{short_iam_port}/health", proc=short_iam_proc)

        # Exporter et démarrer l'application exportée (pour S7, S8, S9)
        exported = _export_and_start_app(
            state["urls"]["gateway"],
            state["accounts"]["user_a"]["email"],
            state["accounts"]["user_a"]["password"],
            tmp_root,
            exp_db,
        )
        extra_procs.extend([exported["exp_proc"], exported["web_proc"]])

        runtime_cfg = {
            "portalUrl": state["urls"]["portal"],
            "gatewayUrl": state["urls"]["gateway"],
            "nocodeUrl": state["urls"]["nocode"],
            "shortTtlIamUrl": f"http://127.0.0.1:{short_iam_port}",
            "exportedWebUrl": exported["web_url"],
            "exportedApiUrl": exported["api_url"],
            "pythonBin": str(VENV_PY),
            "recetteCtlScript": str(RECETTE_CTL),
            "stateFile": str(state_file),
        }
        cfg_file = OUT_E2E / "runtime_config.json"
        cfg_file.write_text(json.dumps(runtime_cfg, indent=2), encoding="utf-8")

        pw_cmd = [NPX_BIN, "playwright", "test", f"--repeat-each={args.repeat_each}"]
        if args.spec:
            pw_cmd.extend(args.spec.split())
        env = os.environ.copy()
        env["E2E_CONFIG_FILE"] = str(cfg_file)
        print(f"\n=== EXECUTION PLAYWRIGHT ({' '.join(pw_cmd)}) ===", flush=True)
        r_pw = subprocess.run(pw_cmd, cwd=str(E2E_DIR), env=env)

        if args.with_mutations:
            _run_mutations(state, exported, runtime_cfg, tmp_root)

        if r_pw.returncode != 0:
            sys.exit(r_pw.returncode)
    finally:
        _stop_procs(extra_procs)
        subprocess.run([str(VENV_PY), str(RECETTE_CTL), "stop", "--state-file", str(state_file)], check=False)
        _drop_db(exp_db)
        shutil.rmtree(tmp_root, ignore_errors=True)


if __name__ == "__main__":
    main()
