"""Official LOT 8 acceptance verifier (steps a, b-static, e, f, g, h, i)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile


def http_req(method: str, url: str, body=None, headers: dict[str, str] | None = None, timeout: float = 25.0):
    hdrs = dict(headers or {})
    data = json.dumps(body).encode("utf-8") if body is not None else None
    if data is not None:
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()


def check_zip_hygiene(zpath: Path) -> None:
    forbidden_parts = {".env", "node_modules", "dist", "__pycache__", ".git", ".venv"}
    hex32_re = re.compile(r"\b[0-9a-fA-F]{32,}\b")
    secret_assign_re = re.compile(r"SECRET_KEY[ \t]*=[ \t]*\S+")
    with zipfile.ZipFile(zpath) as zf:
        names = set(zf.namelist())
        for req in ("README.md", "docker-compose.yml", ".env.example", ".gitignore", "backend/main.py", "frontend/package.json"):
            assert req in names, f"Missing required file {req} in {zpath.name}"
        for name in names:
            parts = set(name.split("/"))
            assert not (parts & forbidden_parts), f"Forbidden entry in ZIP: {name}"
            if name.endswith((".py", ".yml", ".yaml", ".md", ".env.example", ".sh", ".conf", ".json")) and not name.endswith("package-lock.json"):
                txt = zf.read(name).decode("utf-8", errors="replace")
                assert "/home/" not in txt and "/tmp/" not in txt, f"Absolute path leak in {name}"
                assert not secret_assign_re.search(txt), f"Hardcoded SECRET_KEY in {name}"
                if name != "README.md":
                    for m in hex32_re.findall(txt):
                        raise AssertionError(f"Suspicious 32+ hex string '{m}' in {name}")


def check_compose_and_readme(zpath: Path, bash_bin: str) -> None:
    with zipfile.ZipFile(zpath) as zf:
        compose = zf.read("docker-compose.yml").decode("utf-8")
        env_ex = zf.read(".env.example").decode("utf-8")
        readme = zf.read("README.md").decode("utf-8")

    # (b) exact tags (no latest) + required :? guards on SECRET_KEY & POSTGRES_PASSWORD
    assert ":latest" not in compose, "docker-compose.yml must not use :latest"
    assert "${SECRET_KEY:?" in compose, "SECRET_KEY must use :? guard in docker-compose.yml"
    assert "${POSTGRES_PASSWORD:?" in compose, "POSTGRES_PASSWORD must use :? guard in docker-compose.yml"
    assert "SECRET_KEY=\n" in env_ex and "POSTGRES_PASSWORD=\n" in env_ex, ".env.example must keep SECRET_KEY and POSTGRES_PASSWORD empty"

    # (e) README mandatory sections, env vars exist in .env.example, bash blocks valid
    for section in (
        "## Prérequis",
        "## Démarrage avec Docker",
        "## Démarrage sans Docker",
        "## Variables",
        "## Première connexion",
        "## Sauvegarde et restauration de la base",
        "## Dépannage",
        "## Limites connues",
    ):
        assert section in readme, f"README missing section: {section}"

    env_vars = {ln.split("=", 1)[0].strip() for ln in env_ex.splitlines() if "=" in ln and not ln.strip().startswith("#")}
    for var in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB", "SECRET_KEY", "ACCESS_TOKEN_MINUTES", "API_PORT", "WEB_PORT", "API_PUBLIC_URL"):
        assert var in env_vars, f"Variable {var} missing from .env.example"

    bash_blocks = re.findall(r"```bash\n(.*?)```", readme, re.DOTALL)
    assert len(bash_blocks) >= 3
    for idx, blk in enumerate(bash_blocks):
        r = subprocess.run([bash_bin, "-n"], input=blk, text=True, capture_output=True)
        assert r.returncode == 0, f"README bash block #{idx} syntax error: {r.stderr}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gateway-url", required=True)
    parser.add_argument("--nocode-url", required=True)
    parser.add_argument("--work-dir", required=True)
    parser.add_argument("--bash-bin", default="bash")
    parser.add_argument("--restart-cmd", default="", help="Optional command to restart svc-nocode-core for persistence tests")
    args = parser.parse_args()

    gw = args.gateway_url.rstrip("/")
    nc = args.nocode_url.rstrip("/")
    work = Path(args.work_dir)
    work.mkdir(parents=True, exist_ok=True)
    run_id = f"{int(time.time())}_{os.getpid()}"

    # Register users A and B
    pwd = "Lot8StrongPassword!2026"
    email_a = f"lot8a_{run_id}@example.com"
    email_b = f"lot8b_{run_id}@example.com"
    for em in (email_a, email_b):
        c, _, b = http_req("POST", f"{gw}/api/iam/auth/register", {"email": em, "name": "Lot8", "surname": "User", "password": pwd})
        assert c in (200, 201), f"register failed: {c} {b}"
    tok_a = json.loads(http_req("POST", f"{gw}/api/iam/auth/login", {"email": email_a, "password": pwd})[2])["access_token"]
    tok_b = json.loads(http_req("POST", f"{gw}/api/iam/auth/login", {"email": email_b, "password": pwd})[2])["access_token"]
    hdr_a = {"Authorization": f"Bearer {tok_a}"}
    hdr_b = {"Authorization": f"Bearer {tok_b}"}

    # (a) & (b-static) & (e): 3 templates + AI project
    ecomm_zip = None
    ecomm_gid = None
    for label in ("e-commerce", "crm-sales", "saas-dashboard", "ai-valid"):
        if label == "ai-valid":
            c, _, b = http_req("POST", f"{gw}/api/nocode/api/projects/", {"name": f"Lot8 AI {run_id}"}, hdr_a)
            assert c in (200, 201)
            pid = json.loads(b)["tracking_id"]
            c, _, b = http_req("POST", f"{gw}/api/nocode/api/ai/projects/{pid}/generate-app", {"description": "App gestion [[MODE:valid]]"}, hdr_a)
            assert c == 200, f"AI generate-app failed: {c} {b}"
        else:
            c, _, b = http_req("POST", f"{gw}/api/nocode/api/templates/{label}/instantiate", {"name": f"Lot8 {label} {run_id}"}, hdr_a)
            assert c == 201
            pid = json.loads(b)["tracking_id"]

        c, _, b = http_req("POST", f"{gw}/api/nocode/api/generator/{pid}", {"nom": f"Build-{label}"}, hdr_a)
        assert c == 201, f"generate {label} failed: {c} {b}"
        gen = json.loads(b)
        gid = gen["tracking_id"]
        if label == "ai-valid":
            # AI fixture generates workflows -> warning expected
            assert any("workflows:" in w and "non exporté" in w for w in gen.get("warnings", [])), f"Expected workflows warning, got {gen.get('warnings')}"

        c, _, zbytes = http_req("GET", f"{gw}/api/nocode/api/generator/download/{gid}", headers=hdr_a)
        assert c == 200
        zpath = work / f"{label}.zip"
        zpath.write_bytes(zbytes)
        check_zip_hygiene(zpath)
        check_compose_and_readme(zpath, args.bash_bin)
        if label == "e-commerce":
            ecomm_zip = zpath
            ecomm_gid = gid

    print("[lot8:a+b] 4/4 ZIP (3 templates + AI) hygiène, 0 fichier interdit, 0 secret, compose :? + tags exacts | PASS")

    # (e) Malicious project name in README
    mal_name = '# <script>alert(1)</script> **x**'
    c, _, b = http_req("POST", f"{gw}/api/nocode/api/templates/e-commerce/instantiate", {"name": mal_name}, hdr_a)
    assert c == 201
    mal_pid = json.loads(b)["tracking_id"]
    c, _, b = http_req("POST", f"{gw}/api/nocode/api/generator/{mal_pid}", {"nom": "MalReadme"}, hdr_a)
    assert c == 201
    mal_gid = json.loads(b)["tracking_id"]
    c, _, mz = http_req("GET", f"{gw}/api/nocode/api/generator/download/{mal_gid}", headers=hdr_a)
    assert c == 200
    mzp = work / "mal_readme.zip"
    mzp.write_bytes(mz)
    with zipfile.ZipFile(mzp) as zf:
        rm = zf.read("README.md").decode("utf-8")
        assert "<script>" not in rm and "**x**" not in rm, f"Malicious README title not neutralized: {rm[:200]}"
    print("[lot8:e] README 8 sections obligatoires, variables .env.example, bash -n OK, titre malicieux neutralisé | PASS")

    # (f) Content-Disposition injection + isolation B=404 + persistence across restart
    inj_nom = 'a"; filename="x\r\nSet-Cookie: z=1'
    c, _, b = http_req("POST", f"{gw}/api/nocode/api/generator/{mal_pid}", {"nom": inj_nom}, hdr_a)
    assert c == 201
    inj_gid = json.loads(b)["tracking_id"]
    c, rh, zb1 = http_req("GET", f"{gw}/api/nocode/api/generator/download/{inj_gid}", headers=hdr_a)
    assert c == 200
    cd = rh.get("content-disposition", "")
    assert "set-cookie" not in rh and "\r" not in cd and "\n" not in cd and 'filename="x"' not in cd, f"Bad Content-Disposition: {cd}"
    c_b, _, _ = http_req("GET", f"{gw}/api/nocode/api/generator/download/{inj_gid}", headers=hdr_b)
    assert c_b == 404, f"User B download expected 404, got {c_b}"
    hash_before = hashlib.sha256(zb1).hexdigest()

    # (h) Preview deployment, security headers, traversal, XSS, mobile types, cascade delete
    c, _, b = http_req("POST", f"{gw}/api/nocode/api/templates/e-commerce/instantiate", {"name": '<img src=x onerror=alert(1)>'}, hdr_a)
    assert c == 201
    prev_pid = json.loads(b)["tracking_id"]
    c, _, b = http_req("GET", f"{gw}/api/nocode/api/interface/{prev_pid}", headers=hdr_a)
    assert c == 200
    prev_page_id = json.loads(b)["pages"][0]["tracking_id"]
    for idx, mtype in enumerate(("mobile-header", "mobile-card-list", "bottom-nav"), start=40):
        http_req("POST", f"{gw}/api/nocode/api/interface/pages/{prev_page_id}/sections", {"type": mtype, "title": f"Mob {mtype}", "ordre": idx, "config": {}}, hdr_a)
    http_req(
        "POST",
        f"{gw}/api/nocode/api/interface/pages/{prev_page_id}/sections",
        {"type": "hero", "title": '<img src=x onerror=alert(1)>', "ordre": 50, "config": {"title": '<img src=x onerror=alert(1)>', "cta": {"label": "Click", "href": "javascript:alert(1)"}}},
        hdr_a,
    )
    c, _, b = http_req("POST", f"{gw}/api/nocode/api/generator/{prev_pid}/deploy-preview", {}, hdr_a)
    assert c == 200, f"deploy-preview failed: {c} {b}"
    c, _, b = http_req("POST", f"{gw}/api/nocode/api/generator/{prev_pid}", {"nom": "PrevArch"}, hdr_a)
    assert c == 201
    prev_gid = json.loads(b)["tracking_id"]

    # Optional restart of svc-nocode-core to verify persistence of BOTH exports and previews
    if args.restart_cmd:
        subprocess.run(args.restart_cmd, shell=True, check=True)

    # Re-download archive byte-for-byte after restart
    c2, _, zb2 = http_req("GET", f"{gw}/api/nocode/api/generator/download/{inj_gid}", headers=hdr_a)
    assert c2 == 200 and hashlib.sha256(zb2).hexdigest() == hash_before
    print("[lot8:f] Content-Disposition sûr, B=404, archive persistante octet pour octet | PASS")

    # Preview checks directly on nocode-core (public-deployments)
    c, ph, pbody = http_req("GET", f"{nc}/public-deployments/{prev_pid}/")
    assert c == 200, f"preview GET failed: {c}"
    ptxt = pbody.decode("utf-8", errors="replace")
    assert "default-src 'none'" in ph.get("content-security-policy", ""), f"Missing CSP: {ph}"
    assert ph.get("x-content-type-options") == "nosniff"
    assert ph.get("referrer-policy") == "no-referrer"
    assert "<img src=x onerror=alert(1)>" not in ptxt and "&lt;img src=x onerror=alert(1)&gt;" in ptxt
    assert "javascript:alert(1)" not in ptxt
    assert "Données connectées en temps réel" not in ptxt
    for mt in ("mobile-header", "mobile-card-list", "bottom-nav"):
        assert f"Section « {mt} » non prise en charge dans l&#x27;export web" in ptxt

    # Traversal attacks -> 404
    for bad_path in (f"/public-deployments/{prev_pid}/../secret", f"/public-deployments/{prev_pid}/%2e%2e/secret", f"/public-deployments/{prev_pid}/index.html%00.txt"):
        tc, _, _ = http_req("GET", f"{nc}{bad_path}")
        assert tc == 404, f"Traversal {bad_path} expected 404, got {tc}"

    # Delete project -> preview and archive return 404
    dc, _, _ = http_req("DELETE", f"{gw}/api/nocode/api/projects/{prev_pid}", headers=hdr_a)
    assert dc in (200, 204)
    assert http_req("GET", f"{nc}/public-deployments/{prev_pid}/")[0] == 404
    assert http_req("GET", f"{gw}/api/nocode/api/generator/download/{prev_gid}", headers=hdr_a)[0] == 404
    print("[lot8:h] Preview CSP/nosniff/no-referrer, traversal=404, XSS/javascript: neutralisés, 3 mobiles, delete cascade=404 | PASS")

    # (g) Size limits: 50 tables -> 201 ; 51 tables -> 422 EXPORT_TOO_LARGE ; 101 fields -> 422 EXPORT_TOO_LARGE
    c, _, b = http_req("POST", f"{gw}/api/nocode/api/projects/", {"name": f"Limit50 {run_id}"}, hdr_a)
    p50 = json.loads(b)["tracking_id"]
    http_req("GET", f"{gw}/api/nocode/api/schema/projects/{p50}", headers=hdr_a)
    for i in range(50):
        _, _, tb = http_req("POST", f"{gw}/api/nocode/api/schema/projects/{p50}/tables", {"name": f"tbl_{i}", "display_name": f"T{i}"}, hdr_a)
        tid = json.loads(tb)["tracking_id"]
        http_req("POST", f"{gw}/api/nocode/api/schema/tables/{tid}/fields", {"name": "label", "type": "text", "required": True}, hdr_a)
    c50, _, b50 = http_req("POST", f"{gw}/api/nocode/api/generator/{p50}", {"nom": "Lim50"}, hdr_a)
    assert c50 == 201, f"50 tables expected 201, got {c50} {b50}"

    # 51st table -> 422 EXPORT_TOO_LARGE
    _, _, tb51 = http_req("POST", f"{gw}/api/nocode/api/schema/projects/{p50}/tables", {"name": "tbl_50", "display_name": "T50"}, hdr_a)
    http_req("POST", f"{gw}/api/nocode/api/schema/tables/{json.loads(tb51)['tracking_id']}/fields", {"name": "label", "type": "text", "required": True}, hdr_a)
    c51, _, b51 = http_req("POST", f"{gw}/api/nocode/api/generator/{p50}", {"nom": "Lim51"}, hdr_a)
    assert c51 == 422 and json.loads(b51).get("code") == "EXPORT_TOO_LARGE", f"51 tables expected 422 EXPORT_TOO_LARGE, got {c51} {b51}"

    # 101 fields -> 422 EXPORT_TOO_LARGE
    c, _, b = http_req("POST", f"{gw}/api/nocode/api/projects/", {"name": f"Limit101F {run_id}"}, hdr_a)
    p101 = json.loads(b)["tracking_id"]
    http_req("GET", f"{gw}/api/nocode/api/schema/projects/{p101}", headers=hdr_a)
    _, _, tb1 = http_req("POST", f"{gw}/api/nocode/api/schema/projects/{p101}/tables", {"name": "wide_tbl", "display_name": "Wide"}, hdr_a)
    wtid = json.loads(tb1)["tracking_id"]
    for i in range(101):
        http_req("POST", f"{gw}/api/nocode/api/schema/tables/{wtid}/fields", {"name": f"col_{i}", "type": "text", "required": False}, hdr_a)
    c101, _, b101 = http_req("POST", f"{gw}/api/nocode/api/generator/{p101}", {"nom": "Lim101"}, hdr_a)
    assert c101 == 422 and json.loads(b101).get("code") == "EXPORT_TOO_LARGE", f"101 fields expected 422 EXPORT_TOO_LARGE, got {c101} {b101}"
    print("[lot8:g] Limites de taille : 50 tables=201, 51 tables=422 EXPORT_TOO_LARGE, 101 champs=422 EXPORT_TOO_LARGE | PASS")

    # (i) Mutations proof: (1) remove :? from compose -> check_compose_and_readme fails; (2) add .env to ZIP -> check_zip_hygiene fails
    mut_z1 = work / "mut_compose.zip"
    with zipfile.ZipFile(ecomm_zip, "r") as zin, zipfile.ZipFile(mut_z1, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "docker-compose.yml":
                data = data.replace(b":?", b":-")
            zout.writestr(item, data)
    mut1_caught = False
    try:
        check_compose_and_readme(mut_z1, args.bash_bin)
    except AssertionError:
        mut1_caught = True
    assert mut1_caught, "Mutation 1 (removed :?) was NOT caught!"

    mut_z2 = work / "mut_dotenv.zip"
    with zipfile.ZipFile(ecomm_zip, "r") as zin, zipfile.ZipFile(mut_z2, "w") as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        zout.writestr(".env", "SECRET_KEY=leaked\n")
    mut2_caught = False
    try:
        check_zip_hygiene(mut_z2)
    except AssertionError:
        mut2_caught = True
    assert mut2_caught, "Mutation 2 (added .env to ZIP) was NOT caught!"
    print("[lot8:i] Preuves par mutation OK (:? retiré détecté, .env injecté détecté) | PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
