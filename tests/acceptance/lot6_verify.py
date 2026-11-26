"""Full LOT 6 acceptance verifier (steps a..j) for exported backends."""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import zipfile

import asyncpg


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def http_req(
    method: str,
    url: str,
    body=None,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
) -> tuple[int, dict[str, str], bytes]:
    hdrs = dict(headers or {})
    data: bytes | None = None
    if body is not None:
        if isinstance(body, (bytes, bytearray)):
            data = bytes(body)
        elif isinstance(body, str):
            data = body.encode("utf-8")
        else:
            data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()


def wait_health(url: str, proc: subprocess.Popen, log_path: Path, timeout: float = 40.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            log_txt = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
            raise RuntimeError(f"Process exited early (rc={proc.returncode}):\n{log_txt[-2000:]}")
        try:
            code, _, body = http_req("GET", url, timeout=3.0)
            if code == 200 and json.loads(body).get("status") == "ok":
                return
        except Exception:
            pass
        time.sleep(0.35)
    log_txt = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    raise RuntimeError(f"Timed out waiting for {url}:\n{log_txt[-2000:]}")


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


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def make_alg_none_jwt(sub: str) -> str:
    h = b64url(json.dumps({"alg": "none", "typ": "JWT"}).encode("utf-8"))
    p = b64url(json.dumps({"sub": sub, "exp": int(time.time()) + 3600}).encode("utf-8"))
    return f"{h}.{p}."


class DelayedTcpProxy:
    """Forwards 127.0.0.1:listen_port -> target_host:target_port after start()."""

    def __init__(self, listen_port: int, target_host: str, target_port: int):
        self.listen_port = listen_port
        self.target_host = target_host
        self.target_port = target_port
        self._stop = threading.Event()
        self._srv: socket.socket | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", self.listen_port))
        srv.listen(16)
        srv.settimeout(0.5)
        self._srv = srv
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()

    def _pipe(self, src: socket.socket, dst: socket.socket) -> None:
        try:
            while not self._stop.is_set():
                chunk = src.recv(65536)
                if not chunk:
                    break
                dst.sendall(chunk)
        except OSError:
            pass
        finally:
            try:
                dst.shutdown(socket.SHUT_WR)
            except OSError:
                pass

    def _handle(self, client: socket.socket) -> None:
        try:
            remote = socket.create_connection((self.target_host, self.target_port), timeout=5.0)
        except OSError:
            client.close()
            return
        t1 = threading.Thread(target=self._pipe, args=(client, remote), daemon=True)
        t2 = threading.Thread(target=self._pipe, args=(remote, client), daemon=True)
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        client.close()
        remote.close()

    def _accept_loop(self) -> None:
        assert self._srv is not None
        while not self._stop.is_set():
            try:
                client, _ = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(client,), daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        if self._srv is not None:
            try:
                self._srv.close()
            except OSError:
                pass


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

    # Platform auth
    plat_email = f"lot6_plat_{run_id}@example.com"
    plat_pass = "Lot6PlatformPass!2026"
    c, _, b = http_req("POST", f"{gw}/api/iam/auth/register", {"email": plat_email, "name": "Lot6", "surname": "User", "password": plat_pass})
    assert c in (200, 201), f"platform register failed: {c} {b}"
    c, _, b = http_req("POST", f"{gw}/api/iam/auth/login", {"email": plat_email, "password": plat_pass})
    assert c == 200, f"platform login failed: {c} {b}"
    plat_tok = json.loads(b)["access_token"]
    plat_hdr = {"Authorization": f"Bearer {plat_tok}"}

    # Generate 3 templates + 1 AI project
    targets: list[tuple[str, str]] = []
    for tid in ("e-commerce", "crm-sales", "saas-dashboard"):
        c, _, b = http_req("POST", f"{gw}/api/nocode/api/templates/{tid}/instantiate", {"name": f"Lot6 {tid} {run_id}"}, plat_hdr)
        assert c == 201, f"instantiate {tid} failed: {c} {b}"
        targets.append((tid, json.loads(b)["tracking_id"]))

    c, _, b = http_req("POST", f"{gw}/api/nocode/api/projects/", {"name": f"Lot6 AI {run_id}", "description": "App IA"}, plat_hdr)
    assert c in (200, 201)
    ai_pid = json.loads(b)["tracking_id"]
    c, _, b = http_req("POST", f"{gw}/api/nocode/api/ai/projects/{ai_pid}/generate-app", {"description": "App gestion [[MODE:valid]]"}, plat_hdr)
    assert c == 200, f"AI generate-app failed: {c} {b}"
    targets.append(("ai-valid", ai_pid))

    exported_dirs: dict[str, Path] = {}
    for label, pid in targets:
        c, _, b = http_req("POST", f"{gw}/api/nocode/api/generator/{pid}", {"nom": f"Build-{label}"}, plat_hdr)
        assert c == 201, f"generate {label} failed: {c} {b}"
        gid = json.loads(b)["tracking_id"]
        c, _, zbytes = http_req("GET", f"{gw}/api/nocode/api/generator/download/{gid}", headers=plat_hdr)
        assert c == 200
        zpath = work / f"{label}.zip"
        zpath.write_bytes(zbytes)
        edir = work / f"export_{label}"
        with zipfile.ZipFile(zpath) as zf:
            zf.extractall(edir)
        exported_dirs[label] = edir / "backend"

    # Create real host venv & install exported requirements.txt from PyPI
    venv_dir = work / "exported_venv"
    subprocess.run([args.python_bin, "-m", "venv", str(venv_dir)], check=True)
    venv_py = venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    req_file = exported_dirs["e-commerce"] / "requirements.txt"
    subprocess.run([str(venv_py), "-m", "pip", "install", "-q", "-r", str(req_file)], check=True)

    # Helper to start an exported backend
    created_dbs: list[str] = []
    secret_key = "exported-app-super-secret-key-at-least-32-chars!"
    other_secret = "another-different-secret-key-at-least-32-chars!!"

    def make_db(tag: str) -> str:
        db_name = f"lot6_exp_{tag}_{os.getpid()}".replace("-", "_")
        asyncio.run(pg_exec(args.pg_host, args.pg_port, args.pg_user, args.pg_pass, "postgres", f"DROP DATABASE IF EXISTS {db_name} WITH (FORCE)"))
        asyncio.run(pg_exec(args.pg_host, args.pg_port, args.pg_user, args.pg_pass, "postgres", f"CREATE DATABASE {db_name}"))
        created_dbs.append(db_name)
        return db_name

    def start_exported(bdir: Path, db_url: str, extra_env: dict[str, str] | None = None, wait: bool = True):
        port = free_port()
        log_path = work / f"exp_{bdir.parent.name}_{port}.log"
        env = os.environ.copy()
        env.pop("DATABASE_URL", None)
        env.pop("SECRET_KEY", None)
        env.pop("CORS_ORIGINS", None)
        if db_url:
            env["DATABASE_URL"] = db_url
        env["SECRET_KEY"] = secret_key
        if extra_env:
            for k, v in extra_env.items():
                if v is None:
                    env.pop(k, None)
                else:
                    env[k] = v
        fh = open(log_path, "wb")
        proc = subprocess.Popen(
            [str(venv_py), "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(bdir),
            env=env,
            stdout=fh,
            stderr=subprocess.STDOUT,
        )
        url = f"http://127.0.0.1:{port}"
        if wait:
            wait_health(f"{url}/health", proc, log_path)
        return proc, fh, url, log_path

    try:
        # (a) & (c): Boot all 4 exported apps, check /health 200 and EVERY protected route -> 401 on 7 attack vectors
        total_protected_routes = 0
        ecomm_url = ""
        ecomm_db = ""
        ecomm_log = None
        ecomm_proc = None
        ecomm_fh = None

        saas_url = ""
        saas_proc = None
        saas_fh = None

        for label, bdir in exported_dirs.items():
            db_name = make_db(label)
            db_url = f"postgresql://{args.pg_user}:{args.pg_pass}@{args.pg_host}:{args.pg_port}/{db_name}"
            proc, fh, url, log_path = start_exported(bdir, db_url)
            try:
                c, _, b = http_req("GET", f"{url}/health")
                assert c == 200 and json.loads(b) == {"status": "ok"}

                # OpenAPI route sweep (step c)
                c, _, b = http_req("GET", f"{url}/openapi.json")
                assert c == 200
                spec = json.loads(b)
                assert "/config" not in spec["paths"], f"{label}: /config route must be removed!"

                # Register a throwaway user, get token, then delete user from DB for deleted-user token check
                del_email = f"deleted_{label}_{run_id}@example.com"
                c, _, rb = http_req("POST", f"{url}/api/auth/register", {"email": del_email, "password": "ValidPassword123!"})
                assert c == 201
                del_uid = json.loads(rb)["id"]
                c, _, lb = http_req("POST", f"{url}/api/auth/login", {"email": del_email, "password": "ValidPassword123!"})
                assert c == 200
                deleted_tok = json.loads(lb)["access_token"]
                asyncio.run(pg_exec(args.pg_host, args.pg_port, args.pg_user, args.pg_pass, db_name, f"DELETE FROM app_auth_users WHERE id = '{del_uid}'"))

                # Build forged tokens using exported venv's PyJWT
                tok_script = (
                    "import json, sys, time, jwt; "
                    "sub, sec, other = sys.argv[1], sys.argv[2], sys.argv[3]; "
                    "exp_tok = jwt.encode({'sub': sub, 'exp': int(time.time()) - 60}, sec, algorithm='HS256'); "
                    "wrong_sec = jwt.encode({'sub': sub, 'exp': int(time.time()) + 3600}, other, algorithm='HS256'); "
                    "print(json.dumps({'expired': exp_tok, 'wrong_secret': wrong_sec}))"
                )
                forged = json.loads(subprocess.check_output([str(venv_py), "-c", tok_script, del_uid, secret_key, other_secret], text=True))
                tampered_tok = deleted_tok[:-4] + ("AAAA" if not deleted_tok.endswith("AAAA") else "BBBB")
                none_tok = make_alg_none_jwt(del_uid)
                basic_hdr = "Basic " + base64.b64encode(b"user:pass").decode("ascii")

                attack_headers = [
                    ("no_token", {}),
                    ("tampered", {"Authorization": f"Bearer {tampered_tok}"}),
                    ("expired", {"Authorization": f"Bearer {forged['expired']}"}),
                    ("wrong_secret", {"Authorization": f"Bearer {forged['wrong_secret']}"}),
                    ("alg_none", {"Authorization": f"Bearer {none_tok}"}),
                    ("basic_scheme", {"Authorization": basic_hdr}),
                    ("deleted_user", {"Authorization": f"Bearer {deleted_tok}"}),
                ]

                public_paths = {"/health", "/api/auth/register", "/api/auth/login"}
                dummy_uuid = str(uuid.uuid4())
                for path, methods in spec["paths"].items():
                    if path in public_paths:
                        continue
                    concrete = path.replace("{item_id}", dummy_uuid)
                    for method in methods:
                        m = method.upper()
                        if m not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                            continue
                        total_protected_routes += 1
                        payload = {} if m in {"POST", "PUT", "PATCH"} else None
                        for atk_name, hdr in attack_headers:
                            ac, _, _ = http_req(m, f"{url}{concrete}", payload, hdr)
                            assert ac == 401, f"{label} {m} {path} [{atk_name}] expected 401, got {ac}"
            finally:
                if label == "e-commerce":
                    ecomm_url, ecomm_db, ecomm_log, ecomm_proc, ecomm_fh = url, db_name, log_path, proc, fh
                elif label == "saas-dashboard":
                    saas_url, saas_proc, saas_fh = url, proc, fh
                else:
                    stop_proc(proc, fh)

        assert total_protected_routes >= 15, f"Expected >= 15 protected routes, got {total_protected_routes}"
        print(f"[lot6:a] 4/4 backends exportés (3 templates + AI) démarrés en venv hôte + /health 200 | PASS")
        print(f"[lot6:c] {total_protected_routes} routes protégées × 7 vecteurs d'attaque = {total_protected_routes * 7} tests -> 401 | PASS")

        # (b) Startup failure checks + delayed DB availability
        ecomm_dir = exported_dirs["e-commerce"]
        ecomm_db_url = f"postgresql://{args.pg_user}:{args.pg_pass}@{args.pg_host}:{args.pg_port}/{ecomm_db}"
        for case_name, env_over in (
            ("missing_secret", {"SECRET_KEY": None, "DATABASE_URL": ecomm_db_url}),
            ("short_secret_31", {"SECRET_KEY": "a" * 31, "DATABASE_URL": ecomm_db_url}),
            ("missing_db_url", {"DATABASE_URL": None, "SECRET_KEY": secret_key}),
        ):
            env = os.environ.copy()
            env.pop("SECRET_KEY", None)
            env.pop("DATABASE_URL", None)
            for k, v in env_over.items():
                if v is not None:
                    env[k] = v
            res = subprocess.run([str(venv_py), "-c", "import main"], cwd=str(ecomm_dir), env=env, capture_output=True, text=True)
            assert res.returncode != 0, f"Startup check {case_name} should have failed!"
            assert (res.stderr or res.stdout).strip(), f"Startup check {case_name} had no readable error!"

        # Delayed DB availability (4s down, then proxy opens)
        proxy_port = free_port()
        proxy = DelayedTcpProxy(proxy_port, args.pg_host, args.pg_port)
        delayed_db_url = f"postgresql://{args.pg_user}:{args.pg_pass}@127.0.0.1:{proxy_port}/{ecomm_db}"
        d_proc, d_fh, d_url, d_log = start_exported(ecomm_dir, delayed_db_url, wait=False)
        try:
            time.sleep(3.5)
            assert d_proc.poll() is None, "App exited too early while DB was unavailable!"
            proxy.start()
            wait_health(f"{d_url}/health", d_proc, d_log, timeout=25.0)
        finally:
            stop_proc(d_proc, d_fh)
            proxy.stop()
        print("[lot6:b] Démarrage sans SECRET_KEY / 31 chars / sans DATABASE_URL échoue ; reprise DB après délai OK | PASS")

        # (d) Auth contract tests on e-commerce exported app
        app_email = f"client_{run_id}@example.com"
        app_pass = "SuperSecretPwd!2026"
        c, _, b = http_req("POST", f"{ecomm_url}/api/auth/register", {"email": app_email, "password": app_pass})
        assert c == 201 and json.loads(b)["email"] == app_email.lower()
        # Same email UPPERCASE -> 409
        c, _, _ = http_req("POST", f"{ecomm_url}/api/auth/register", {"email": app_email.upper(), "password": app_pass})
        assert c == 409, f"Expected 409 on uppercase duplicate email, got {c}"
        # Validation 422 cases
        bad_auth_bodies = [
            {"email": "not-an-email", "password": app_pass},
            {"email": "short@example.com", "password": "1234567"},
            {"email": "long73@example.com", "password": "a" * 73},
            {"email": "emoji@example.com", "password": "😀" * 19},  # 76 UTF-8 bytes > 72
            {},
            b"{invalid json",
            {"email": "extra@example.com", "password": app_pass, "role": "admin"},
        ]
        for body in bad_auth_bodies:
            c, _, _ = http_req("POST", f"{ecomm_url}/api/auth/register", body)
            assert c == 422, f"Expected 422 for {body!r}, got {c}"

        # Wrong password vs unknown email: same code, same message, comparable time
        t0 = time.perf_counter()
        c_wp, _, b_wp = http_req("POST", f"{ecomm_url}/api/auth/login", {"email": app_email, "password": "WrongPassword!99"})
        dt_wp = time.perf_counter() - t0
        t1 = time.perf_counter()
        c_ue, _, b_ue = http_req("POST", f"{ecomm_url}/api/auth/login", {"email": f"nobody_{run_id}@example.com", "password": "WrongPassword!99"})
        dt_ue = time.perf_counter() - t1
        assert c_wp == 401 and c_ue == 401
        assert json.loads(b_wp) == json.loads(b_ue), f"Login error mismatch: {b_wp} vs {b_ue}"
        assert abs(dt_wp - dt_ue) < 0.5, f"Timing gap too large: wp={dt_wp:.3f}s ue={dt_ue:.3f}s"

        # Valid login + /me
        c, _, b = http_req("POST", f"{ecomm_url}/api/auth/login", {"email": app_email, "password": app_pass})
        assert c == 200
        tok_data = json.loads(b)
        assert tok_data["token_type"] == "bearer" and tok_data["expires_in"] == 3600
        app_tok = tok_data["access_token"]
        app_hdr = {"Authorization": f"Bearer {app_tok}"}
        c, _, b = http_req("GET", f"{ecomm_url}/api/auth/me", headers=app_hdr)
        assert c == 200 and json.loads(b)["email"] == app_email.lower()
        print(f"[lot6:d] Auth (register/409/422/emoji-bytes/login timing delta={abs(dt_wp-dt_ue)*1000:.1f}ms/me) | PASS")

        # (e) Data CRUD, validation, payloads, pagination on products & saas subscriptions (date)
        c, _, b = http_req("GET", f"{ecomm_url}/api/products", headers=app_hdr)
        assert c == 200 and json.loads(b) == {"items": [], "total": 0}

        # Validation 422 cases on products
        bad_products = [
            ({"price": 10.0, "stock_quantity": 5}, "title"),
            ({"title": None, "price": 10.0, "stock_quantity": 5}, "title"),
            ({"title": "P", "price": "abc", "stock_quantity": 5}, "price"),
            (b'{"title":"P","price":NaN,"stock_quantity":5}', "price"),
            (b'{"title":"P","price":Infinity,"stock_quantity":5}', "price"),
            ({"title": "x" * 10001, "price": 10.0, "stock_quantity": 5}, "title"),
            ({"title": "P", "price": 10.0, "stock_quantity": 5, "unknown_col": 1}, "unknown_col"),
        ]
        for body, expected_field in bad_products:
            c, _, b = http_req("POST", f"{ecomm_url}/api/products", body, app_hdr)
            assert c == 422, f"Expected 422 for {body!r}, got {c} {b}"
            assert expected_field in b.decode("utf-8", errors="replace"), f"Field {expected_field} not named in 422: {b}"

        # Invalid date "2026-13-45" on saas-dashboard subscriptions
        c, _, _ = http_req("POST", f"{saas_url}/api/auth/register", {"email": app_email, "password": app_pass})
        c, _, b = http_req("POST", f"{saas_url}/api/auth/login", {"email": app_email, "password": app_pass})
        saas_hdr = {"Authorization": f"Bearer {json.loads(b)['access_token']}"}
        c, _, b = http_req(
            "POST",
            f"{saas_url}/api/subscriptions",
            {"organization_id": str(uuid.uuid4()), "client_name": "Acme", "plan_name": "Pro", "status": "active", "started_at": "2026-13-45", "mrr_amount": 99.0},
            saas_hdr,
        )
        assert c == 422 and "started_at" in b.decode("utf-8", errors="replace")

        # SQLi, XSS, accents, emoji round-trip
        sqli_title = "'; DROP TABLE products;-- <script>alert(1)</script> Éléphant 🚀"
        c, _, b = http_req("POST", f"{ecomm_url}/api/products", {"title": sqli_title, "price": 42.5, "description": "Café ☕", "stock_quantity": 10}, app_hdr)
        assert c == 201
        prod = json.loads(b)
        prod_id = prod["id"]
        assert prod["title"] == sqli_title and prod["description"] == "Café ☕"

        # Partial PUT (modifies only price, keeps title/description/stock_quantity)
        c, _, b = http_req("PUT", f"{ecomm_url}/api/products/{prod_id}", {"price": 99.9}, app_hdr)
        assert c == 200
        upd = json.loads(b)
        assert upd["price"] == 99.9 and upd["title"] == sqli_title and upd["stock_quantity"] == 10

        # Non-UUID & non-existent UUID -> 404
        for bad_id in ("abc", str(uuid.uuid4())):
            c, _, _ = http_req("GET", f"{ecomm_url}/api/products/{bad_id}", headers=app_hdr)
            assert c == 404, f"Expected 404 for {bad_id}, got {c}"

        # Pagination invalid params -> 422
        for qs in ("limit=0", "limit=-1", "limit=201", "limit=x", "offset=-1"):
            c, _, _ = http_req("GET", f"{ecomm_url}/api/products?{qs}", headers=app_hdr)
            assert c == 422, f"Expected 422 for ?{qs}, got {c}"

        # (f) Relations: unknown FK -> 422 ; delete parent with child -> 409 HAS_CHILDREN ; delete child then parent -> 204
        c, _, b = http_req(
            "POST",
            f"{ecomm_url}/api/orders",
            {"product_id": str(uuid.uuid4()), "order_number": "ORD-BAD", "customer_name": "Bob", "total_ttc": 50.0, "delivery_status": "new"},
            app_hdr,
        )
        assert c == 422, f"Expected 422 on unknown FK, got {c} {b}"

        c, _, b = http_req(
            "POST",
            f"{ecomm_url}/api/orders",
            {"product_id": prod_id, "order_number": "ORD-001", "customer_name": "Alice", "total_ttc": 99.9, "delivery_status": "paid"},
            app_hdr,
        )
        assert c == 201
        order_id = json.loads(b)["id"]

        c, _, b = http_req("DELETE", f"{ecomm_url}/api/products/{prod_id}", headers=app_hdr)
        assert c == 409 and json.loads(b).get("code") == "HAS_CHILDREN", f"Expected 409 HAS_CHILDREN, got {c} {b}"

        c, _, _ = http_req("DELETE", f"{ecomm_url}/api/orders/{order_id}", headers=app_hdr)
        assert c == 204
        # Double delete -> 404
        c, _, _ = http_req("DELETE", f"{ecomm_url}/api/orders/{order_id}", headers=app_hdr)
        assert c == 404
        # Now parent can be deleted -> 204
        c, _, _ = http_req("DELETE", f"{ecomm_url}/api/products/{prod_id}", headers=app_hdr)
        assert c == 204
        print("[lot6:f] Relations FK UUID (parent inconnu=422, delete avec enfant=409 HAS_CHILDREN, delete après enfant=204) | PASS")

        # 120 rows pagination stability check (no dupes, no gaps, total=120)
        for i in range(120):
            c, _, _ = http_req("POST", f"{ecomm_url}/api/products", {"title": f"Item {i:03d}", "price": float(i + 1), "stock_quantity": 1}, app_hdr)
            assert c == 201
        seen_ids: list[str] = []
        for off, exp_len in ((0, 50), (50, 50), (100, 20)):
            c, _, b = http_req("GET", f"{ecomm_url}/api/products?limit=50&offset={off}", headers=app_hdr)
            assert c == 200
            pg = json.loads(b)
            assert pg["total"] == 120 and len(pg["items"]) == exp_len
            seen_ids.extend(item["id"] for item in pg["items"])
        assert len(seen_ids) == 120 and len(set(seen_ids)) == 120
        print("[lot6:e] Données CRUD, 422 par type/NaN/Infinity/date/10001/extra, SQLi/XSS/emoji, 404, PUT partiel, pagination 120 lignes | PASS")

        # (g) CORS preflight
        c_ok, h_ok, _ = http_req("OPTIONS", f"{ecomm_url}/api/products", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
        assert c_ok == 200 and h_ok.get("access-control-allow-origin") == "http://localhost:5173"
        assert h_ok.get("access-control-allow-origin") != "*"
        _, h_bad, _ = http_req("OPTIONS", f"{ecomm_url}/api/products", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
        assert "access-control-allow-origin" not in h_bad
        print("[lot6:g] CORS preflight origine autorisée OK, https://evil.example bloquée, 0 wildcard * | PASS")

        # (h) Invalid names -> 422 EXPORT_INVALID_NAMES, no ZIP written
        invalid_cases = [
            ("space_table", "Clients 2026", ["name"]),
            ("accent_field", "clients", ["Prénom"]),
            ("reserved_users", "users", ["label"]),
            ("reserved_auth", "auth", ["label"]),
            ("reserved_config", "config", ["label"]),
            ("system_field_id", "items", ["id"]),
            ("system_field_created", "items", ["created_at"]),
            ("dup_case_fields", "items", ["Nom", "nom"]),
            ("len_64", "a" * 64, ["label"]),
            ("empty_table", "empty_tbl", []),
            ("malicious_field", "items", ['x"); import os; os.system("id") #']),
        ]
        for cname, tname, fnames in invalid_cases:
            c, _, b = http_req("POST", f"{gw}/api/nocode/api/projects/", {"name": f"BadName {cname} {run_id}"}, plat_hdr)
            assert c in (200, 201)
            bpid = json.loads(b)["tracking_id"]
            c, _, b = http_req("GET", f"{gw}/api/nocode/api/schema/projects/{bpid}", headers=plat_hdr)
            assert c == 200, f"get schema {cname} failed: {c} {b}"
            c, _, b = http_req("POST", f"{gw}/api/nocode/api/schema/projects/{bpid}/tables", {"name": tname, "display_name": tname}, plat_hdr)
            assert c in (200, 201), f"create table {cname} failed: {c} {b}"
            btid = json.loads(b)["tracking_id"]
            for fn in fnames:
                c, _, b = http_req("POST", f"{gw}/api/nocode/api/schema/tables/{btid}/fields", {"name": fn, "type": "text", "required": True}, plat_hdr)
                assert c in (200, 201), f"create field {cname}/{fn} failed: {c} {b}"
            c, _, b = http_req("POST", f"{gw}/api/nocode/api/generator/{bpid}", {"nom": f"BadGen-{cname}"}, plat_hdr)
            assert c == 422, f"Case {cname} expected 422, got {c} {b}"
            err_body = json.loads(b)
            assert err_body.get("code") == "EXPORT_INVALID_NAMES" and isinstance(err_body.get("detail"), list) and len(err_body["detail"]) >= 1
        print(f"[lot6:h] {len(invalid_cases)}/11 cas de noms invalides (+ injection Python) -> 422 EXPORT_INVALID_NAMES | PASS")

        # (i) Grep zero backdoors + mutation proof (inject test-token -> auth check fails)
        for label, bdir in exported_dirs.items():
            for fp in bdir.rglob("*"):
                if fp.is_file():
                    txt = fp.read_text(encoding="utf-8", errors="replace")
                    for bad in ("test-token", "{BASE_URL}", 'allow_origins=["*"]', "allow_origins=['*']", "postgres:postgres"):
                        assert bad not in txt, f"{label}: forbidden '{bad}' found in {fp}"

        # (j) Logs check on clean ecomm_log before stopping
        ecomm_fh.flush()
        clean_logs = ecomm_log.read_text(encoding="utf-8", errors="replace")
        assert app_pass not in clean_logs, "Password leaked into exported backend logs!"
        assert app_tok not in clean_logs, "JWT token leaked into exported backend logs!"

        # Mutated copy for (i) backdoor detection & (j) 500 handler
        mut_dir = work / "mutated_backend"
        shutil.copytree(ecomm_dir, mut_dir)
        sec_file = mut_dir / "core" / "security.py"
        sec_txt = sec_file.read_text(encoding="utf-8")
        sec_file.write_text(
            sec_txt.replace(
                "user_id = decode_access_token(credentials.credentials)",
                'if credentials.credentials == "test-token":\n        return db.query(User).first()\n    user_id = decode_access_token(credentials.credentials)',
            ),
            encoding="utf-8",
        )
        main_file = mut_dir / "main.py"
        main_file.write_text(
            main_file.read_text(encoding="utf-8") + '\n@app.get("/api/_boom")\ndef boom():\n    raise RuntimeError("secret-boom-trace")\n',
            encoding="utf-8",
        )
        m_proc, m_fh, m_url, m_log = start_exported(mut_dir, ecomm_db_url)
        try:
            # Mutation proof (i): test-token now bypasses 401 and returns 200 -> proves our auth suite catches backdoors
            mc, _, _ = http_req("GET", f"{m_url}/api/auth/me", headers={"Authorization": "Bearer test-token"})
            assert mc == 200, f"Mutated test-token backdoor expected 200, got {mc}"

            # 500 handler proof (j): no stacktrace in HTTP body, trace only in server logs
            bc, _, bb = http_req("GET", f"{m_url}/api/_boom")
            assert bc == 500, f"Expected 500 from /api/_boom, got {bc}"
            assert json.loads(bb) == {"detail": "Erreur interne"}, f"Unexpected 500 body: {bb}"
            assert "secret-boom-trace" not in bb.decode("utf-8", errors="replace")
            m_fh.flush()
            time.sleep(0.2)
            assert "secret-boom-trace" in m_log.read_text(encoding="utf-8", errors="replace")
        finally:
            stop_proc(m_proc, m_fh)

        print("[lot6:i] 0 porte dérobée dans les ZIP + preuve par mutation test-token (me=200 au lieu de 401) | PASS")
        print("[lot6:j] 0 mot de passe / jeton dans les logs + 500 JSON {'detail':'Erreur interne'} sans stacktrace (trace dans logs) | PASS")
        return 0
    finally:
        stop_proc(ecomm_proc, ecomm_fh)
        stop_proc(saas_proc, saas_fh)
        for dbn in created_dbs:
            try:
                asyncio.run(pg_exec(args.pg_host, args.pg_port, args.pg_user, args.pg_pass, "postgres", f"DROP DATABASE IF EXISTS {dbn} WITH (FORCE)"))
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
