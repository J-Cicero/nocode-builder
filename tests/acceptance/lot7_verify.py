"""Full LOT 7 acceptance verifier (steps b, c, d, f) against real exported backends and Node/npm."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile

import asyncpg


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def npm_cmd() -> str:
    return "npm.cmd" if os.name == "nt" else "npm"


def npx_cmd() -> str:
    return "npx.cmd" if os.name == "nt" else "npx"


def run_npm(args: list[str], cwd: Path, check: bool = True) -> subprocess.CompletedProcess:
    res = subprocess.run([npm_cmd()] + args, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and res.returncode != 0:
        raise RuntimeError(f"npm {args} failed (rc={res.returncode}):\n{res.stdout}\n{res.stderr}")
    return res


def http_req(method: str, url: str, body=None, headers: dict[str, str] | None = None, timeout: float = 20.0):
    hdrs = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8") if not isinstance(body, (bytes, bytearray, str)) else (body.encode("utf-8") if isinstance(body, str) else bytes(body))
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def wait_http(url: str, proc: subprocess.Popen, log_path: Path, timeout: float = 40.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Process exited ({proc.returncode}):\n{log_path.read_text(encoding='utf-8', errors='replace')[-2000:]}")
        try:
            code, _ = http_req("GET", url, timeout=3.0)
            if code == 200:
                return
        except Exception:
            pass
        time.sleep(0.35)
    raise RuntimeError(f"Timeout waiting for {url}")


def stop_proc(proc: subprocess.Popen | None, fh) -> None:
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
    if fh is not None:
        fh.close()


async def pg_exec(host: str, port: int, user: str, password: str, database: str, sql: str) -> None:
    conn = await asyncpg.connect(host=host, port=port, user=user, password=password, database=database)
    try:
        await conn.execute(sql)
    finally:
        await conn.close()


NODE_CONTRACT_SCRIPT = r"""
import { pathToFileURL } from 'node:url';
import assert from 'node:assert/strict';

const [apiJsPath, apiUrl, tableName, samplePayloadJson, updatePayloadJson, badPayloadJson, expiredToken] = process.argv.slice(2);
const api = await import(pathToFileURL(apiJsPath).href);

let realCalls = 0;
const origFetch = globalThis.fetch;
const countedFetch = async (...args) => {
  realCalls += 1;
  return origFetch(...args);
};

api.configureApi({ apiUrl, fetchImpl: countedFetch, timeoutMs: 15000, storageKey: 'node_contract_tok' });

const email = `lot7_${Date.now()}_${Math.floor(Math.random()*1e6)}@example.com`;
const password = 'Lot7NodePassword!2026';

// 1. register
const reg = await api.register({ email, password });
assert.equal(reg.email, email.toLowerCase());

// 2. duplicate register -> 409 normalized
let err409 = null;
try {
  await api.register({ email: email.toUpperCase(), password });
} catch (e) {
  err409 = e;
}
assert.equal(err409?.status, 409);

// 3. login & me
const tok = await api.login({ email, password });
assert.ok(typeof tok.access_token === 'string' && tok.access_token.length > 10);
const me = await api.me();
assert.equal(me.email, email.toLowerCase());

// 4. create, list with pagination, update, 422 normalized, remove
const created = await api.create(tableName, JSON.parse(samplePayloadJson));
assert.ok(created.id);

const listed = await api.list(tableName, { limit: 10, offset: 0 });
assert.ok(Array.isArray(listed.items) && typeof listed.total === 'number' && listed.total >= 1);

const updated = await api.update(tableName, created.id, JSON.parse(updatePayloadJson));
assert.equal(updated.id, created.id);

let err422 = null;
try {
  await api.create(tableName, JSON.parse(badPayloadJson));
} catch (e) {
  err422 = e;
}
assert.equal(err422?.status, 422);
assert.ok(err422?.fieldErrors && Object.keys(err422.fieldErrors).length >= 1);

await api.remove(tableName, created.id);

// 5. 401 on expired token -> clears token and emits auth:expired
let expiredFired = false;
api.onAuthExpired(() => { expiredFired = true; });
api.setToken(expiredToken);
let err401 = null;
try {
  await api.list(tableName, { limit: 5, offset: 0 });
} catch (e) {
  err401 = e;
}
assert.equal(err401?.status, 401);
assert.equal(api.getToken(), null);
assert.equal(expiredFired, true);

console.log(JSON.stringify({ ok: true, realCalls }));
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gateway-url", required=True)
    parser.add_argument("--pg-host", default="127.0.0.1")
    parser.add_argument("--pg-port", type=int, required=True)
    parser.add_argument("--pg-user", default="postgres")
    parser.add_argument("--pg-pass", required=True)
    parser.add_argument("--work-dir", required=True)
    parser.add_argument("--python-bin", default=sys.executable)
    args = parser.parse_args()

    gw = args.gateway_url.rstrip("/")
    work = Path(args.work_dir)
    work.mkdir(parents=True, exist_ok=True)
    run_id = f"{int(time.time())}_{os.getpid()}"
    contract_mjs = work / "run_contract.mjs"
    contract_mjs.write_text(NODE_CONTRACT_SCRIPT, encoding="utf-8")

    # Platform auth
    plat_email = f"lot7_plat_{run_id}@example.com"
    plat_pass = "Lot7PlatformPass!2026"
    c, b = http_req("POST", f"{gw}/api/iam/auth/register", {"email": plat_email, "name": "Lot7", "surname": "User", "password": plat_pass})
    assert c in (200, 201), f"platform register failed: {c} {b}"
    c, b = http_req("POST", f"{gw}/api/iam/auth/login", {"email": plat_email, "password": plat_pass})
    assert c == 200
    plat_hdr = {"Authorization": f"Bearer {json.loads(b)['access_token']}"}

    # Instantiate 3 templates + 1 AI project
    specs = [
        ("e-commerce", "products", {"title": "Chaussures", "price": 59.9, "description": "Cuir", "stock_quantity": 10}, {"price": 49.9}, {"price": "bad"}),
        ("crm-sales", "companies", {"company_name": "Acme Corp", "industry": "Tech", "website": "https://acme.example"}, {"industry": "SaaS"}, {"unknown_extra": 1}),
        ("saas-dashboard", "organizations", {"org_name": "Pulse SAS", "billing_email": "billing@pulse.example", "plan_tier": "pro"}, {"plan_tier": "enterprise"}, {"billing_email": "not-an-email"}),
        ("ai-valid", "clients", {"full_name": "Jean Dupont", "email": "jean@pressing.example", "phone": "0600000000"}, {"phone": "0700000000"}, {"email": "bad"}),
    ]

    exported: dict[str, Path] = {}
    for label, *_ in specs:
        if label == "ai-valid":
            c, b = http_req("POST", f"{gw}/api/nocode/api/projects/", {"name": f"Lot7 AI {run_id}", "description": "App IA"}, plat_hdr)
            assert c in (200, 201)
            pid = json.loads(b)["tracking_id"]
            c, b = http_req("POST", f"{gw}/api/nocode/api/ai/projects/{pid}/generate-app", {"description": "App pressing [[MODE:valid]]"}, plat_hdr)
            assert c == 200, f"AI generate-app failed: {c} {b}"
        else:
            c, b = http_req("POST", f"{gw}/api/nocode/api/templates/{label}/instantiate", {"name": f"Lot7 {label} {run_id}"}, plat_hdr)
            assert c == 201, f"instantiate {label} failed: {c} {b}"
            pid = json.loads(b)["tracking_id"]

        c, b = http_req("POST", f"{gw}/api/nocode/api/generator/{pid}", {"nom": f"Build-{label}"}, plat_hdr)
        assert c == 201, f"generate {label} failed: {c} {b}"
        gen = json.loads(b)
        if label != "ai-valid":
            assert gen.get("warnings", []) == [], f"Template {label} produced unexpected warnings: {gen.get('warnings')}"
        c, zbytes = http_req("GET", f"{gw}/api/nocode/api/generator/download/{gen['tracking_id']}", headers=plat_hdr)
        assert c == 200
        zpath = work / f"{label}.zip"
        zpath.write_bytes(zbytes)
        edir = work / f"export_{label}"
        with zipfile.ZipFile(zpath) as zf:
            zf.extractall(edir)
        exported[label] = edir

    # Create host venv once for exported backends
    venv_dir = work / "exported_venv"
    subprocess.run([args.python_bin, "-m", "venv", str(venv_dir)], check=True)
    venv_py = venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run([str(venv_py), "-m", "pip", "install", "-q", "-r", str(exported["e-commerce"] / "backend" / "requirements.txt")], check=True)

    secret_key = "lot7-exported-app-secret-key-at-least-32-chars!"
    expired_tok = subprocess.check_output(
        [str(venv_py), "-c", "import sys, time, jwt; print(jwt.encode({'sub':'00000000-0000-0000-0000-000000000001','exp':int(time.time())-30}, sys.argv[1], algorithm='HS256'))", secret_key],
        text=True,
    ).strip()

    created_dbs: list[str] = []
    total_real_calls = 0
    vitest_passed_summary = ""

    def start_backend(label: str):
        db_name = f"lot7_exp_{label}_{os.getpid()}".replace("-", "_")
        asyncio.run(pg_exec(args.pg_host, args.pg_port, args.pg_user, args.pg_pass, "postgres", f"DROP DATABASE IF EXISTS {db_name} WITH (FORCE)"))
        asyncio.run(pg_exec(args.pg_host, args.pg_port, args.pg_user, args.pg_pass, "postgres", f"CREATE DATABASE {db_name}"))
        created_dbs.append(db_name)
        port = free_port()
        log_path = work / f"back_{label}_{port}.log"
        env = os.environ.copy()
        env["DATABASE_URL"] = f"postgresql://{args.pg_user}:{args.pg_pass}@{args.pg_host}:{args.pg_port}/{db_name}"
        env["SECRET_KEY"] = secret_key
        env["ACCESS_TOKEN_MINUTES"] = "1"
        env["CORS_ORIGINS"] = "http://127.0.0.1:4173,http://localhost:5173"
        fh = open(log_path, "wb")
        proc = subprocess.Popen(
            [str(venv_py), "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(exported[label] / "backend"),
            env=env,
            stdout=fh,
            stderr=subprocess.STDOUT,
        )
        url = f"http://127.0.0.1:{port}"
        wait_http(f"{url}/health", proc, log_path)
        return proc, fh, url

    try:
        # (b) Real contract via exported frontend/src/runtime/api.js under Node for all 4 projects
        ecomm_back = None
        for label, tbl, create_body, upd_body, bad_body in specs:
            proc, fh, url = start_backend(label)
            try:
                api_js = exported[label] / "frontend" / "src" / "runtime" / "api.js"
                out = subprocess.check_output(
                    [
                        "node",
                        str(contract_mjs),
                        str(api_js),
                        url,
                        tbl,
                        json.dumps(create_body),
                        json.dumps(upd_body),
                        json.dumps(bad_body),
                        expired_tok,
                    ],
                    text=True,
                    encoding="utf-8",
                )
                res_obj = json.loads(out.strip().splitlines()[-1])
                assert res_obj.get("ok") is True
                total_real_calls += int(res_obj["realCalls"])
            finally:
                if label == "e-commerce":
                    ecomm_back = (proc, fh, url)
                else:
                    stop_proc(proc, fh)
        print(f"[lot7:b] Contrat réel api.js sous Node sur 4/4 backends exportés ({total_real_calls} appels HTTP réels) | PASS")

        # (c) For each template: npm ci && npm test && npm run build + connected_to.fields + grep forbidden + legacy/unknown warnings
        for label in ("e-commerce", "crm-sales", "saas-dashboard"):
            fdir = exported[label] / "frontend"
            assert (fdir / "public" / "config.json").is_file()
            site_cfg = json.loads((fdir / "src" / "site.config.json").read_text(encoding="utf-8"))
            for pg in site_cfg["pages"]:
                for sec in pg["sections"]:
                    if sec.get("connected_to"):
                        assert len(sec["connected_to"].get("fields", [])) > 0, f"{label}: empty connected_to.fields on {sec}"
            for sf in (fdir / "src").rglob("*"):
                if sf.is_file() and ".test." not in sf.name:
                    txt = sf.read_text(encoding="utf-8", errors="replace")
                    for bad in ("test-token", "dangerouslySetInnerHTML", "localStorage"):
                        assert bad not in txt, f"{label}: forbidden '{bad}' in {sf}"
            run_npm(["ci", "--prefer-offline"], fdir)
            vt = run_npm(["test"], fdir)
            run_npm(["run", "build"], fdir)
            assert (fdir / "dist" / "index.html").is_file()
            assert (fdir / "dist" / "config.json").is_file()
            passed_lines = [ln.strip() for ln in vt.stdout.splitlines() if "passed" in ln and "Tests" in ln]
            if passed_lines:
                vitest_passed_summary = passed_lines[-1]

        # Custom project with old string columns + unknown form field -> expected warnings + EXPORT_NOTES.md
        c, b = http_req("POST", f"{gw}/api/nocode/api/templates/saas-dashboard/instantiate", {"name": f"Lot7 LegacyWarn {run_id}"}, plat_hdr)
        assert c == 201
        wpid = json.loads(b)["tracking_id"]
        c, b = http_req("GET", f"{gw}/api/nocode/api/interface/{wpid}", headers=plat_hdr)
        assert c == 200
        wpage_id = json.loads(b)["pages"][0]["tracking_id"]
        c, _ = http_req(
            "POST",
            f"{gw}/api/nocode/api/interface/pages/{wpage_id}/sections",
            {"type": "data-table", "title": "OldCols", "ordre": 80, "connecte_a": "organizations", "config": {"table": "organizations", "columns": ["Nom", "Email"]}},
            plat_hdr,
        )
        assert c in (200, 201)
        c, _ = http_req(
            "POST",
            f"{gw}/api/nocode/api/interface/pages/{wpage_id}/sections",
            {"type": "form", "title": "BadFieldForm", "ordre": 81, "connecte_a": "organizations", "config": {"table": "organizations", "fields": [{"name": "ghost_field", "label": "Fantôme", "type": "text"}]}},
            plat_hdr,
        )
        assert c in (200, 201)
        c, b = http_req("POST", f"{gw}/api/nocode/api/generator/{wpid}", {"nom": "Build-LegacyWarn"}, plat_hdr)
        assert c == 201
        wgen = json.loads(b)
        warns = wgen.get("warnings", [])
        assert any("obsolète" in w for w in warns), f"Expected legacy columns warning, got {warns}"
        assert any("ghost_field" in w for w in warns), f"Expected unknown form field warning, got {warns}"
        c, wz = http_req("GET", f"{gw}/api/nocode/api/generator/download/{wgen['tracking_id']}", headers=plat_hdr)
        assert c == 200
        wzpath = work / "legacy_warn.zip"
        wzpath.write_bytes(wz)
        with zipfile.ZipFile(wzpath) as zf:
            assert "frontend/EXPORT_NOTES.md" in zf.namelist()
        print(f"[lot7:c] 3/3 templates npm ci+test({vitest_passed_summary})+build + connected_to.fields + 0 forbidden + warnings legacy/unknown OK | PASS")

        # (d) Mutations:
        # 1) Remove Authorization header in copy of api.js -> real contract fails (401)
        mut_api_dir = work / "mut_api"
        shutil.copytree(exported["e-commerce"] / "frontend" / "src" / "runtime", mut_api_dir)
        mut_api_js = mut_api_dir / "api.js"
        mut_api_js.write_text(
            mut_api_js.read_text(encoding="utf-8").replace("headers.Authorization = `Bearer ${token}`;", "// MUTATED: Authorization removed"),
            encoding="utf-8",
        )
        m1 = subprocess.run(
            [
                "node",
                str(contract_mjs),
                str(mut_api_js),
                ecomm_back[2],
                "products",
                json.dumps({"title": "M", "price": 1.0, "stock_quantity": 1}),
                json.dumps({"price": 2.0}),
                json.dumps({"price": "bad"}),
                expired_tok,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        assert m1.returncode != 0, "Mutation 1 (Authorization removed) should have failed!"

        # 2) Replace cell rendering with dangerouslySetInnerHTML in DataTableSection.jsx -> Vitest XSS test fails!
        mut_front = exported["e-commerce"] / "frontend"
        dt_file = mut_front / "src" / "runtime" / "sections" / "DataTableSection.jsx"
        dt_orig = dt_file.read_text(encoding="utf-8")
        try:
            dt_file.write_text(
                dt_orig.replace(
                    "<td key={cIdx} title={formatted.full || undefined}>\n                            {formatted.text}\n                          </td>",
                    "<td key={cIdx} dangerouslySetInnerHTML={{ __html: formatted.text }} />",
                ),
                encoding="utf-8",
            )
            m2 = run_npm(["test"], mut_front, check=False)
            assert m2.returncode != 0, "Mutation 2 (innerHTML/XSS) should have failed Vitest!"
        finally:
            dt_file.write_text(dt_orig, encoding="utf-8")
        print(f"[lot7:d] Preuves par mutation OK (auth_removed_rc={m1.returncode}, innerHTML_xss_rc={m2.returncode}) | PASS")

        # (f) Static serving via vite preview + Node verification of index.html and config.json
        prev_port = free_port()
        prev_log = work / "vite_preview.log"
        prev_fh = open(prev_log, "wb")
        prev_proc = subprocess.Popen(
            [npx_cmd(), "vite", "preview", "--host", "127.0.0.1", "--port", str(prev_port), "--strictPort"],
            cwd=str(exported["e-commerce"] / "frontend"),
            stdout=prev_fh,
            stderr=subprocess.STDOUT,
        )
        try:
            wait_http(f"http://127.0.0.1:{prev_port}/", prev_proc, prev_log, timeout=25.0)
            node_check = (
                "const base = process.argv[1]; "
                "const r1 = await fetch(base + '/'); "
                "const html = await r1.text(); "
                "if (r1.status !== 200 || !html.includes('<div id=\"root\">')) process.exit(2); "
                "const r2 = await fetch(base + '/config.json'); "
                "const cfg = await r2.json(); "
                "if (r2.status !== 200 || !cfg.apiUrl) process.exit(3); "
                "console.log('PREVIEW_OK', cfg.apiUrl);"
            )
            p_out = subprocess.check_output(["node", "--input-type=module", "-e", node_check, f"http://127.0.0.1:{prev_port}"], text=True).strip()
            assert "PREVIEW_OK" in p_out
            print(f"[lot7:f] vite preview sert index.html + config.json ({p_out}) | PASS")
        finally:
            stop_proc(prev_proc, prev_fh)

        if ecomm_back:
            stop_proc(ecomm_back[0], ecomm_back[1])

        print("=== RESULTAT E2E LOT 7 (POSTGRES 17 + NODE/NPM + VITE PREVIEW): 100% PASS ===")
        return 0
    finally:
        for dbn in created_dbs:
            try:
                asyncio.run(pg_exec(args.pg_host, args.pg_port, args.pg_user, args.pg_pass, "postgres", f"DROP DATABASE IF EXISTS {dbn} WITH (FORCE)"))
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
