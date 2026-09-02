#!/usr/bin/env python3
"""Serve Bunlog locally on loopback only."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from protocol import MAX_INPUT_BYTES, validated_response


APP_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = APP_ROOT.parent
WEB_ROOT = APP_ROOT / "web"
MAX_UPLOAD_BYTES = MAX_INPUT_BYTES
RUNTIME_ROOT = APP_ROOT / ".sandbox-work" / "bunlog-app-runtime"
ALLOWED_WORK_ROOT = APP_ROOT / ".sandbox-work"
RUNNER = APP_ROOT / "runner.py"
ANALYSIS_LOCK = threading.Lock()
ALLOWED_HOSTS = {"127.0.0.1:8765", "localhost:8765"}
ALLOWED_ORIGINS = {"http://127.0.0.1:8765", "http://localhost:8765"}
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; connect-src 'self'; img-src 'self'; style-src 'self'; "
    "script-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
sys.dont_write_bytecode = True


class BunlogHandler(SimpleHTTPRequestHandler):
    """A small API that deliberately never logs request bodies or paths."""

    server_version = "Bunlog"
    sys_version = ""

    def log_message(self, _format: str, *_args: object) -> None:
        return

    def setup(self) -> None:
        super().setup()
        self.connection.settimeout(30)

    def end_headers(self) -> None:
        self.send_header("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        super().end_headers()

    def do_GET(self) -> None:  # noqa: N802
        if not self._trusted_host():
            self._json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "untrusted_host"})
            return
        requested_path = urlparse(self.path).path
        if requested_path in {"/", "/index.html"}:
            self.path = "/index.html"
        elif requested_path in {"/app.js", "/styles.css"}:
            self.path = requested_path
        else:
            self._json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "not_found"})
            return
        super().do_GET()

    def translate_path(self, path: str) -> str:
        parsed = urlparse(path)
        name = parsed.path.rsplit("/", 1)[-1]
        return str(WEB_ROOT / name)

    def do_POST(self) -> None:  # noqa: N802
        if not self._trusted_host():
            self._json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "untrusted_host"})
            return
        origin = self.headers.get("Origin")
        if origin is not None and origin not in ALLOWED_ORIGINS:
            self._json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "untrusted_origin"})
            return
        parsed = urlparse(self.path)
        if parsed.path != "/api/analyze":
            self._json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "not_found"})
            return
        if self.headers.get("Transfer-Encoding") is not None:
            self._json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "error": "unsupported_transfer_encoding"},
            )
            return
        if self.headers.get_content_type() != "application/octet-stream":
            self._json(
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                {"ok": False, "error": "file_type_required"},
            )
            return
        mode = parse_qs(parsed.query).get("mode", ["femtobun"])[0]
        if mode not in {"femtobun", "compare"}:
            self._json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_mode"})
            return
        length = self._content_length()
        if length is None:
            self._json(HTTPStatus.LENGTH_REQUIRED, {"ok": False, "error": "content_length_required"})
            return
        if length > MAX_UPLOAD_BYTES:
            self._json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"ok": False, "error": "upload_too_large"})
            return

        try:
            RUNTIME_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
            RUNTIME_ROOT.chmod(0o700)
        except OSError:
            self._json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"ok": False, "error": "storage_unavailable"},
            )
            return
        if not ANALYSIS_LOCK.acquire(blocking=False):
            self._json(HTTPStatus.TOO_MANY_REQUESTS, {"ok": False, "error": "analysis_busy"})
            return
        upload_path = RUNTIME_ROOT / f"upload-{uuid.uuid4().hex}.log"
        response_status = HTTPStatus.OK
        response_payload: dict[str, object]
        try:
            self._stream_to(upload_path, length)
            response_payload = self._analyze(upload_path, mode)
        except ValueError:
            response_status = HTTPStatus.BAD_REQUEST
            response_payload = {"ok": False, "error": "incomplete_upload"}
        except subprocess.TimeoutExpired:
            response_status = HTTPStatus.GATEWAY_TIMEOUT
            response_payload = {"ok": False, "error": "analysis_timed_out"}
        except RuntimeError:
            response_status = HTTPStatus.INTERNAL_SERVER_ERROR
            response_payload = {"ok": False, "error": "analysis_unavailable"}
        except OSError:
            response_status = HTTPStatus.INTERNAL_SERVER_ERROR
            response_payload = {"ok": False, "error": "storage_unavailable"}
        finally:
            cleanup_failed = False
            try:
                upload_path.unlink(missing_ok=True)
            except OSError:
                cleanup_failed = True
            ANALYSIS_LOCK.release()
        if cleanup_failed:
            response_status = HTTPStatus.INTERNAL_SERVER_ERROR
            response_payload = {"ok": False, "error": "cleanup_failed"}
        self._json(response_status, response_payload)

    def _trusted_host(self) -> bool:
        return self.headers.get("Host") in ALLOWED_HOSTS

    def _content_length(self) -> int | None:
        raw = self.headers.get("Content-Length")
        if raw is None or not raw.isascii() or not raw.isdecimal():
            return None
        try:
            value = int(raw)
        except ValueError:
            return None
        return value if value >= 0 else None

    def _stream_to(self, destination: Path, expected: int) -> None:
        received = 0
        deadline = time.monotonic() + 60
        read = getattr(self.rfile, "read1", self.rfile.read)
        descriptor = os.open(
            destination,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
        )
        with os.fdopen(descriptor, "wb") as handle:
            while received < expected:
                if time.monotonic() >= deadline:
                    raise ValueError("upload deadline exceeded")
                try:
                    piece = read(min(64 * 1024, expected - received))
                except TimeoutError as error:
                    raise ValueError("upload timed out") from error
                if not piece:
                    raise ValueError("incomplete upload")
                received += len(piece)
                if received > MAX_UPLOAD_BYTES:
                    raise ValueError("upload too large")
                handle.write(piece)

    def _analyze(self, upload_path: Path, mode: str) -> dict[str, object]:
        run_dir = RUNTIME_ROOT / f"run-{uuid.uuid4().hex}"
        command = [
            str(RUNNER),
            "--input",
            str(upload_path),
            "--run-dir",
            str(run_dir),
            "--mode",
            mode,
        ]
        environment = {
            **os.environ,
            "FBU_SANDBOX_WORK_DIR": str(RUNTIME_ROOT),
            "FBU_ALLOWED_WORK_ROOT": str(ALLOWED_WORK_ROOT),
            "FBU_SANDBOX_TIMEOUT": "150",
        }
        try:
            completed = subprocess.run(
                [str(PROJECT_ROOT / "sandbox" / "run"), "--python", *command],
                cwd=PROJECT_ROOT,
                env=environment,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=180,
                check=False,
            )
            if completed.returncode == 124:
                raise subprocess.TimeoutExpired(command, 150)
            if completed.returncode != 0:
                raise RuntimeError("sandboxed analysis failed")
            try:
                payload = json.loads(completed.stdout)
                return validated_response(
                    payload,
                    expected_mode=mode,
                    expected_input_bytes=upload_path.stat().st_size,
                )
            except (json.JSONDecodeError, RuntimeError, OSError) as error:
                raise RuntimeError("invalid analysis response") from error
        finally:
            # Native code and generated sources are disposable, like the input.
            if run_dir.exists():
                shutil.rmtree(run_dir, ignore_errors=True)

    def _json(self, status: HTTPStatus, payload: dict[str, object]) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    RUNTIME_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    RUNTIME_ROOT.chmod(0o700)
    for stale_upload in RUNTIME_ROOT.glob("upload-*.log"):
        stale_upload.unlink(missing_ok=True)
    for stale_run in RUNTIME_ROOT.glob("run-*"):
        if stale_run.is_dir():
            shutil.rmtree(stale_run, ignore_errors=True)
    server = ThreadingHTTPServer(("127.0.0.1", 8765), BunlogHandler)
    server.daemon_threads = True
    print("Bunlog is listening on http://127.0.0.1:8765", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
