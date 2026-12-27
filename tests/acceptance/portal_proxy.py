"""Serveur statique SPA + reverse-proxy local pour la recette de portal-user (Lot 12).

Sert frontend/portal-user/build/ sur un port libre local et relaie :
  - /api/*                -> gateway (IAM + nocode-core)
  - /public-deployments/* -> svc-nocode-core
Ainsi le navigateur fonctionne en same-origin strict sur http://127.0.0.1:<port>.
"""
from __future__ import annotations

import argparse
import http.client
import mimetypes
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def make_handler(build_dir: Path, gateway_url: str, nocode_url: str):
    gw_parsed = urllib.parse.urlparse(gateway_url)
    nc_parsed = urllib.parse.urlparse(nocode_url)

    class PortalProxyHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _proxy(self, target_parsed):
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length) if length > 0 else None
            headers = {}
            for k, v in self.headers.items():
                if k.lower() in ("host", "connection", "transfer-encoding"):
                    continue
                headers[k] = v
            conn = http.client.HTTPConnection(target_parsed.hostname, target_parsed.port, timeout=120)
            try:
                conn.request(self.command, self.path, body=body, headers=headers)
                resp = conn.getresponse()
                resp_body = resp.read()
                self.send_response(resp.status)
                for hk, hv in resp.getheaders():
                    if hk.lower() in ("transfer-encoding", "connection", "content-length"):
                        continue
                    self.send_header(hk, hv)
                self.send_header("Content-Length", str(len(resp_body)))
                self.end_headers()
                try:
                    self.wfile.write(resp_body)
                except BrokenPipeError:
                    pass
            except Exception:
                err_body = b'{"detail":"Service indisponible"}'
                self.send_response(502)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(err_body)))
                self.end_headers()
                try:
                    self.wfile.write(err_body)
                except BrokenPipeError:
                    pass
            finally:
                conn.close()

        def _serve_static(self):
            clean_path = urllib.parse.urlparse(self.path).path.lstrip("/")
            candidate = (build_dir / clean_path).resolve()
            try:
                candidate.relative_to(build_dir.resolve())
            except ValueError:
                self.send_error(404)
                return

            if not candidate.is_file():
                candidate = build_dir / "index.html"
            if not candidate.is_file():
                self.send_error(404, "Build portal-user introuvable")
                return

            data = candidate.read_bytes()
            ctype, _ = mimetypes.guess_type(str(candidate))
            self.send_response(200)
            self.send_header("Content-Type", ctype or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            try:
                self.wfile.write(data)
            except BrokenPipeError:
                pass

        def do_GET(self):
            if self.path.startswith("/api/"):
                self._proxy(gw_parsed)
            elif self.path.startswith("/public-deployments/"):
                self._proxy(nc_parsed)
            else:
                self._serve_static()

        def do_POST(self):
            if self.path.startswith("/api/"):
                self._proxy(gw_parsed)
            else:
                self.send_error(404)

        def do_PUT(self):
            if self.path.startswith("/api/"):
                self._proxy(gw_parsed)
            else:
                self.send_error(404)

        def do_PATCH(self):
            if self.path.startswith("/api/"):
                self._proxy(gw_parsed)
            else:
                self.send_error(404)

        def do_DELETE(self):
            if self.path.startswith("/api/"):
                self._proxy(gw_parsed)
            else:
                self.send_error(404)

        def do_OPTIONS(self):
            if self.path.startswith("/api/"):
                self._proxy(gw_parsed)
            else:
                self.send_response(204)
                self.end_headers()

    return PortalProxyHandler


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--build-dir", required=True)
    parser.add_argument("--gateway-url", required=True)
    parser.add_argument("--nocode-url", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()

    handler = make_handler(Path(args.build_dir), args.gateway_url, args.nocode_url)
    server = ThreadingHTTPServer((args.host, args.port), handler)
    print(f"portal-proxy listening on http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
