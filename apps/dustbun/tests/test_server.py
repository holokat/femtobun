from __future__ import annotations

import hashlib
import http.client
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path


APP_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = APP_ROOT.parents[1]
sys.path.insert(0, str(APP_ROOT))

from build_wasm import build  # noqa: E402
from server import DustbunServer  # noqa: E402


class DustbunServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = DustbunServer(0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def request(
        self,
        path: str,
        *,
        method: str = "GET",
        host: str | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
        headers = {"Host": host or f"127.0.0.1:{self.port}"}
        connection.request(method, path, headers=headers)
        response = connection.getresponse()
        body = response.read()
        result = response.status, {key: value for key, value in response.getheaders()}, body
        connection.close()
        return result

    def test_index_is_loopback_only_static_ui_with_security_headers(self) -> None:
        status, headers, body = self.request("/")
        self.assertEqual(200, status)
        self.assertIn(b"See what a folder weighs.", body)
        self.assertEqual("text/html; charset=utf-8", headers["Content-Type"])
        self.assertEqual("no-store", headers["Cache-Control"])
        self.assertEqual("DENY", headers["X-Frame-Options"])
        self.assertEqual("nosniff", headers["X-Content-Type-Options"])
        self.assertEqual("same-origin", headers["Cross-Origin-Resource-Policy"])
        self.assertIn("camera=()", headers["Permissions-Policy"])
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
        self.assertIn("'wasm-unsafe-eval'", headers["Content-Security-Policy"])
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertNotIn("'unsafe-inline'", headers["Content-Security-Policy"])

    def test_only_allowlisted_assets_are_served_with_exact_types(self) -> None:
        cases = {
            "/app.js": "text/javascript; charset=utf-8",
            "/files.js": "text/javascript; charset=utf-8",
            "/kernel.js": "text/javascript; charset=utf-8",
            "/kernel-meta.json": "application/json; charset=utf-8",
            "/kernel.wasm": "application/wasm",
            "/styles.css": "text/css; charset=utf-8",
        }
        for path, expected_type in cases.items():
            with self.subTest(path=path):
                status, headers, body = self.request(path)
                self.assertEqual(200, status)
                self.assertEqual(expected_type, headers["Content-Type"])
                self.assertEqual(str(len(body)), headers["Content-Length"])
        self.assertEqual(404, self.request("/../README.md")[0])
        self.assertEqual(404, self.request("/app.js?cache=1")[0])

    def test_invalid_hosts_and_mutating_methods_are_rejected(self) -> None:
        status, _, body = self.request("/", host="example.com")
        self.assertEqual(400, status)
        self.assertEqual({"ok": False, "error": "invalid_host"}, json.loads(body))
        for method in ("HEAD", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "CONNECT", "TRACE", "PROPFIND"):
            with self.subTest(method=method):
                status, headers, body = self.request("/", method=method)
                self.assertEqual(405, status)
                self.assertEqual("application/json; charset=utf-8", headers["Content-Type"])
                self.assertEqual("nosniff", headers["X-Content-Type-Options"])
                self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
                if method == "HEAD":
                    self.assertEqual(b"", body)
                else:
                    self.assertEqual("method_not_allowed", json.loads(body)["error"])


class DustbunArtifactTests(unittest.TestCase):
    def test_checked_in_receipt_matches_wasm_and_femtobun_module(self) -> None:
        web = APP_ROOT / "web"
        metadata = json.loads((web / "kernel-meta.json").read_text(encoding="utf-8"))
        wasm = (web / "kernel.wasm").read_bytes()
        module = (PROJECT_ROOT / "examples" / "checked_sum.fbu").read_bytes()
        self.assertEqual("dustbun.kernel/1", metadata["schema"])
        self.assertEqual("checked_sum", metadata["program_id"])
        self.assertEqual(len(wasm), metadata["wasm_bytes"])
        self.assertEqual(hashlib.sha256(wasm).hexdigest(), metadata["wasm_sha256"])
        self.assertEqual(len(module), metadata["module_bytes"])
        self.assertEqual(hashlib.sha256(module).hexdigest(), metadata["module_sha256"])

    def test_wasm_build_is_reproducible_on_this_toolchain(self) -> None:
        expected_wasm = (APP_ROOT / "web" / "kernel.wasm").read_bytes()
        with tempfile.TemporaryDirectory(prefix="dustbun-test-") as directory:
            metadata = build(Path(directory))
            actual_wasm = (Path(directory) / "kernel.wasm").read_bytes()
        self.assertEqual(expected_wasm, actual_wasm)
        self.assertEqual(hashlib.sha256(actual_wasm).hexdigest(), metadata["wasm_sha256"])

    def test_browser_logic_and_wasm_kernel_in_node(self) -> None:
        completed = subprocess.run(
            ["node", str(APP_ROOT / "tests" / "web.test.mjs")],
            cwd=PROJECT_ROOT,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr or completed.stdout)
        self.assertEqual("Dustbun web tests passed", completed.stdout.strip())

    def test_interface_copy_is_sentence_case_and_css_avoids_broad_transitions(self) -> None:
        index = (APP_ROOT / "web" / "index.html").read_text(encoding="utf-8")
        css = (APP_ROOT / "web" / "styles.css").read_text(encoding="utf-8")
        app = (APP_ROOT / "web" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("text-transform: uppercase", css)
        self.assertNotIn("transition: all", css)
        self.assertIn("prefers-reduced-motion: reduce", css)
        self.assertIn("prefers-reduced-motion: reduce", app)
        self.assertNotIn("http://", index)
        self.assertNotIn("https://", index)
        self.assertNotIn("—", index)


if __name__ == "__main__":
    unittest.main()
