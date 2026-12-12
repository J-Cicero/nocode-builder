"""Lot 10 — Vérification complète de portal-user :
  a. Audit statique AST (frontend_audit.mjs) sur src/
  b. Contrat OpenAPI (extrait tous les appels src/api/*.js vs openapi.json réel de svc-iam + svc-nocode-core, >= 20)
  c/d/e/f. npm test (Vitest) + npm run build (taille du bundle affichée)
  g. 4 mutations (bouton mort, suppression erreur API, route stub, chemin API inexistant)
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PORTAL = ROOT / "frontend" / "portal-user"
NODE_BIN = "node.exe" if os.name == "nt" else "node"
NPM_BIN = "npm.cmd" if os.name == "nt" else "npm"


def _normalize_path(p: str) -> str:
    p = re.sub(r"\$\{[^}]+\}", "{param}", p)
    p = re.sub(r"\{[^}]+\}", "{param}", p)
    return p.rstrip("/") or "/"


def _load_backend_openapi_routes() -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    os.environ.setdefault("SECRET_KEY", "lot10-contract-ephemeral-secret-key-32c")
    os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:5432/d")

    sys.path.insert(0, str(ROOT / "backend" / "svc-iam"))
    from app.main import app as iam_app

    iam_paths = iam_app.openapi()["paths"]
    sys.path.pop(0)
    for k in list(sys.modules):
        if k == "app" or k.startswith("app."):
            del sys.modules[k]

    sys.path.insert(0, str(ROOT / "backend" / "svc-nocode-core"))
    from app.main import app as nc_app

    nc_paths = nc_app.openapi()["paths"]

    iam_set: set[tuple[str, str]] = set()
    for p, methods in iam_paths.items():
        for m in methods:
            if m.lower() in ("get", "post", "put", "patch", "delete"):
                iam_set.add((m.upper(), _normalize_path(p)))

    nc_set: set[tuple[str, str]] = set()
    for p, methods in nc_paths.items():
        for m in methods:
            if m.lower() in ("get", "post", "put", "patch", "delete"):
                nc_set.add((m.upper(), _normalize_path(p)))

    return iam_set, nc_set


def check_api_contract(api_dir: Path, iam_set: set[tuple[str, str]], nc_set: set[tuple[str, str]]) -> int:
    # Extract path constants and client.<method>(PATHS.x...) pairs from each domain module
    const_re = re.compile(r"(\w+)\s*:\s*(?:\([^)]*\)\s*=>\s*)?([`\"'])([^`\"']+)\2")
    call_re = re.compile(r"client\.(get|post|put|patch|delete)\(\s*(\w+)_PATHS\.(\w+)")

    checked = 0
    mismatches: list[str] = []

    for f in sorted(api_dir.glob("*Api.js")):
        txt = f.read_text(encoding="utf-8")
        is_iam = f.name == "authApi.js"
        paths_map = {m.group(1): m.group(3) for m in const_re.finditer(txt)}
        for cm in call_re.finditer(txt):
            method = cm.group(1).upper()
            key = cm.group(3)
            raw_path = paths_map.get(key)
            assert raw_path, f"Path constant {key} introuvable dans {f.name}"
            checked += 1
            if is_iam:
                ok = (method, _normalize_path(raw_path)) in iam_set or (
                    method,
                    _normalize_path("/api" + raw_path),
                ) in iam_set
            else:
                ok = (method, _normalize_path("/api" + raw_path)) in nc_set or (
                    method,
                    _normalize_path(raw_path),
                ) in nc_set
            if not ok:
                mismatches.append(f"{f.name}: {method} {raw_path}")

    assert checked >= 20, f"Contrat API insuffisant : {checked} < 20 appels vérifiés"
    if mismatches:
        raise AssertionError(f"Appels API sans route OpenAPI correspondante : {mismatches}")
    return checked


def main() -> None:
    # a. Audit statique AST
    r_audit = subprocess.run(
        [NODE_BIN, "scripts/frontend_audit.mjs", "src"],
        cwd=str(PORTAL),
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_audit.returncode == 0, f"Audit AST échoué:\n{r_audit.stdout}\n{r_audit.stderr}"
    print(f"[lot10:a_ast_audit] {r_audit.stdout.strip()} | PASS", flush=True)

    # b. Contrat OpenAPI (>= 20 appels)
    iam_set, nc_set = _load_backend_openapi_routes()
    n_calls = check_api_contract(PORTAL / "src" / "api", iam_set, nc_set)
    print(f"[lot10:b_openapi_contract] {n_calls} appels vérifiés contre OpenAPI (svc-iam={len(iam_set)}, nocode-core={len(nc_set)}) | PASS", flush=True)

    # c/d/e/f. Vitest + Production Build
    r_test = subprocess.run([NPM_BIN, "test"], cwd=str(PORTAL), capture_output=True, text=True, timeout=180)
    assert r_test.returncode == 0, f"npm test échoué:\n{r_test.stdout}\n{r_test.stderr}"
    print(f"[lot10:cdef_vitest] Vitest PASS\n{r_test.stdout.strip()}", flush=True)

    r_build = subprocess.run([NPM_BIN, "run", "build"], cwd=str(PORTAL), capture_output=True, text=True, timeout=240)
    assert r_build.returncode == 0, f"npm run build échoué:\n{r_build.stdout}\n{r_build.stderr}"
    build_dir = PORTAL / "build"
    total_bytes = sum(p.stat().st_size for p in build_dir.rglob("*") if p.is_file())
    print(f"[lot10:f_build] Build production OK (taille={total_bytes / 1024:.1f} Ko) | PASS", flush=True)

    # g. 4 Mutations
    tmp = Path(tempfile.mkdtemp(prefix="lot10_mutations_"))
    try:
        # Mutation 1: dead <button> -> audit fails
        m1 = tmp / "mut1"
        shutil.copytree(PORTAL / "src", m1)
        (m1 / "MutDeadBtn.jsx").write_text("export default function M(){ return <button>Mort</button>; }\n", encoding="utf-8")
        r_m1 = subprocess.run([NODE_BIN, str(PORTAL / "scripts" / "frontend_audit.mjs"), str(m1)], capture_output=True, text=True)
        assert r_m1.returncode != 0 and "DEAD_BUTTON" in r_m1.stderr
        print("[lot10:g_mut1_dead_button] bouton sans onClick bien détecté (DEAD_BUTTON) | PASS", flush=True)

        # Mutation 2: stub route page -> audit fails
        m2 = tmp / "mut2"
        shutil.copytree(PORTAL / "src", m2)
        (m2 / "pages" / "MutStubPage.jsx").write_text("export default function MutStubPage(){ return <div>Stub</div>; }\n", encoding="utf-8")
        r_m2 = subprocess.run([NODE_BIN, str(PORTAL / "scripts" / "frontend_audit.mjs"), str(m2)], capture_output=True, text=True)
        assert r_m2.returncode != 0 and "STUB_ROUTE_PAGE" in r_m2.stderr
        print("[lot10:g_mut2_stub_route] page stub bien détectée (STUB_ROUTE_PAGE) | PASS", flush=True)

        # Mutation 3: nonexistent API path -> contract check fails
        m3 = tmp / "mut3_api"
        shutil.copytree(PORTAL / "src" / "api", m3)
        p_proj = m3 / "projectsApi.js"
        p_proj.write_text(p_proj.read_text(encoding="utf-8").replace("'/projects/'", "'/projects-does-not-exist/'", 1), encoding="utf-8")
        try:
            check_api_contract(m3, iam_set, nc_set)
            raise AssertionError("Mutation 3 aurait dû échouer au contrôle de contrat OpenAPI !")
        except AssertionError as exc:
            assert "projects-does-not-exist" in str(exc)
        print("[lot10:g_mut3_bad_api_path] chemin API inexistant bien rejeté par le contrat OpenAPI | PASS", flush=True)

        # Mutation 4: remove error normalization in client.js (return 500 raw detail) -> api_errors.test.js fails
        client_path = PORTAL / "src" / "api" / "client.js"
        orig_client = client_path.read_text(encoding="utf-8")
        try:
            mut_client = orig_client.replace(
                "message: 'Le serveur a rencontré un problème.',",
                "message: String(detail || 'raw'),",
                1,
            )
            client_path.write_text(mut_client, encoding="utf-8", newline="\n")
            r_m4 = subprocess.run(
                [NPM_BIN, "test", "--", "tests/api_errors.test.js"],
                cwd=str(PORTAL),
                capture_output=True,
                text=True,
                timeout=120,
            )
            assert r_m4.returncode != 0, "Mutation 4 aurait dû faire échouer api_errors.test.js !"
            print("[lot10:g_mut4_error_display] fuite détail 500 bien détectée par api_errors.test.js | PASS", flush=True)
        finally:
            client_path.write_text(orig_client, encoding="utf-8", newline="\n")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("=== LOT 10 VERIFICATION: 100% PASS ===", flush=True)


if __name__ == "__main__":
    main()
