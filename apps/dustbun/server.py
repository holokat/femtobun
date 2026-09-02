#!/usr/bin/env python3
"""Serve Dustbun on a fixed loopback interface with strict response headers."""

from __future__ import annotations

import argparse
import json
import mimetypes
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit


HOST = "127.0.0.1"
DEFAULT_PORT = 8766
WEB_ROOT = Path(__file__).resolve().parent / "web"
ROUTES = {
    "/": "index.html",
    "/app.js": "app.js",
    "/files.js": "files.js",
    "/kernel.js": "kernel.js",
    "/kernel-meta.json": "kernel-meta.json",
    "/kernel.wasm": "kernel.wasm",
    "/styles.css": "styles.css",
}


class DustbunServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, port: int):
        super().__init__((HOST, port), DustbunHandler)
        actual_port = self.server_address[1]
        self.allowed_hosts = {
            f"127.0.0.1:{actual_port}",
            f"localhost:{actual_port}",
            f"[::1]:{actual_port}",
        }


class DustbunHandler(BaseHTTPRequestHandler):
    server_version = "Dustbun"
    sys_version = ""

    def do_GET(self) -> None:
        if not self._host_allowed():
            self._send_error(HTTPStatus.BAD_REQUEST, "invalid_host")
            return
        parsed = urlsplit(self.path)
        if parsed.query or parsed.fragment:
            self._send_error(HTTPStatus.NOT_FOUND, "not_found")
            return
        route = unquote(parsed.path)
        filename = ROUTES.get(route)
        if filename is None:
            self._send_error(HTTPStatus.NOT_FOUND, "not_found")
            return
        path = WEB_ROOT / filename
        try:
            payload = path.read_bytes()
        except OSError:
            self._send_error(HTTPStatus.SERVICE_UNAVAILABLE, "app_unavailable")
            return
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        if filename.endswith(".wasm"):
            content_type = "application/wasm"
        elif filename.endswith(".js"):
            content_type = "text/javascript; charset=utf-8"
        elif filename.endswith(".json"):
            content_type = "application/json; charset=utf-8"
        elif filename.endswith(".css"):
            content_type = "text/css; charset=utf-8"
        elif filename.endswith(".html"):
            content_type = "text/html; charset=utf-8"
        self.send_response(HTTPStatus.OK)
        self._security_headers()
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_HEAD(self) -> None:
        self._send_error(HTTPStatus.METHOD_NOT_ALLOWED, "method_not_allowed")

    def do_POST(self) -> None:
        self._send_error(HTTPStatus.METHOD_NOT_ALLOWED, "method_not_allowed")

    def do_PUT(self) -> None:
        self._send_error(HTTPStatus.METHOD_NOT_ALLOWED, "method_not_allowed")

    def do_DELETE(self) -> None:
        self._send_error(HTTPStatus.METHOD_NOT_ALLOWED, "method_not_allowed")

    def do_PATCH(self) -> None:
        self._send_error(HTTPStatus.METHOD_NOT_ALLOWED, "method_not_allowed")

    def do_OPTIONS(self) -> None:
        self._send_error(HTTPStatus.METHOD_NOT_ALLOWED, "method_not_allowed")

    def do_CONNECT(self) -> None:
        self._send_error(HTTPStatus.METHOD_NOT_ALLOWED, "method_not_allowed")

    def do_TRACE(self) -> None:
        self._send_error(HTTPStatus.METHOD_NOT_ALLOWED, "method_not_allowed")

    def send_error(
        self,
        code: int,
        message: str | None = None,
        explain: str | None = None,
    ) -> None:
        """Keep parser and unknown-method errors inside the JSON/header boundary."""
        del message, explain
        if code == HTTPStatus.NOT_IMPLEMENTED:
            self._send_error(HTTPStatus.METHOD_NOT_ALLOWED, "method_not_allowed")
            return
        try:
            status = HTTPStatus(code)
        except ValueError:
            status = HTTPStatus.BAD_REQUEST
        self._send_error(status, "request_rejected")

    def log_message(self, _format: str, *_args: object) -> None:
        return

    def _host_allowed(self) -> bool:
        host = self.headers.get("Host")
        return isinstance(self.server, DustbunServer) and host in self.server.allowed_hosts

    def _security_headers(self) -> None:
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; "
            "connect-src 'self'; img-src 'self' data:; media-src 'none'; "
            "object-src 'none'; worker-src 'none'; frame-src 'none'; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        )
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Permissions-Policy",
            "camera=(), geolocation=(), microphone=(), payment=(), serial=(), usb=()",
        )
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Permitted-Cross-Domain-Policies", "none")

    def _send_error(self, status: HTTPStatus, code: str) -> None:
        payload = json.dumps({"ok": False, "error": code}, separators=(",", ":")).encode()
        self.send_response(status)
        self._security_headers()
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Serve Dustbun on loopback")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("port must be between 1024 and 65535")
    return args


def main() -> int:
    args = parse_args()
    server = DustbunServer(args.port)
    print(f"Dustbun is ready at http://{HOST}:{args.port}", flush=True)
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
