from __future__ import annotations

import http.client
import json
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path


APP_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP_ROOT))
import runner  # noqa: E402
import server  # noqa: E402
from protocol import U64_MAX, named_summary, validated_response  # noqa: E402


class RunnerSummaryTests(unittest.TestCase):
    def test_named_summary_keeps_every_abi_slot(self) -> None:
        values = [3, 2, 1, 20, 0, 1, 0, 2, 0, 0, 0, 0, 1, 0, 1, 0]
        self.assertEqual(runner.named_summary(values)["valid_records"], "2")
        self.assertFalse(runner.named_summary(values)["byte_sum_overflow"])

    def test_checked_summary_rejects_inconsistent_totals(self) -> None:
        with self.assertRaises(RuntimeError):
            runner.checked_summary([1] * 16)

    def test_checked_summary_accepts_valid_aggregate(self) -> None:
        values = [3, 2, 1, 20, 0, 1, 0, 2, 0, 0, 0, 0, 1, 0, 1, 0]
        self.assertEqual(runner.checked_summary(values), values)

    def test_checked_summary_rejects_values_above_u64(self) -> None:
        values = [1, 1, 0, U64_MAX + 1, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0]
        with self.assertRaises(RuntimeError):
            runner.checked_summary(values)

    def test_named_summary_preserves_u64_as_decimal_text(self) -> None:
        values = [1, 1, 0, U64_MAX, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0]
        self.assertEqual(named_summary(values)["known_response_bytes"], str(U64_MAX))

    def test_runner_requires_the_sandbox_marker(self) -> None:
        previous_active = runner.os.environ.pop("FBU_SANDBOX_ACTIVE", None)
        previous_root = runner.os.environ.pop("FBU_SANDBOX_WORK_DIR", None)
        try:
            with self.assertRaises(RuntimeError):
                runner.sandbox_work_root()
        finally:
            if previous_active is not None:
                runner.os.environ["FBU_SANDBOX_ACTIVE"] = previous_active
            if previous_root is not None:
                runner.os.environ["FBU_SANDBOX_WORK_DIR"] = previous_root

    def test_response_allowlist_rejects_extra_fields(self) -> None:
        values = [1, 1, 0, 12, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0]
        payload = {
            "ok": True,
            "mode": "femtobun",
            "input_bytes": 86,
            "passes": 1,
            "summary": named_summary(values),
            "engines": [{"engine": "femtobun", "elapsed_ns_total": 100}],
            "raw_line": "private",
        }
        with self.assertRaises(RuntimeError):
            validated_response(payload, expected_mode="femtobun", expected_input_bytes=86)


class StubHandler(server.BunlogHandler):
    observed_body = b""
    observed_mode = ""
    observed_permissions = 0

    def _analyze(self, upload_path: Path, mode: str) -> dict[str, object]:
        type(self).observed_body = upload_path.read_bytes()
        type(self).observed_mode = mode
        type(self).observed_permissions = stat.S_IMODE(upload_path.stat().st_mode)
        return {"ok": True, "mode": mode, "input_bytes": upload_path.stat().st_size}


class ServerBoundaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.previous_runtime = server.RUNTIME_ROOT
        server.RUNTIME_ROOT = Path(self.temporary.name) / "runtime"
        StubHandler.observed_body = b""
        StubHandler.observed_mode = ""
        StubHandler.observed_permissions = 0
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        server.RUNTIME_ROOT = self.previous_runtime
        self.temporary.cleanup()

    def request(self, method: str, path: str, body: bytes | None = None, headers: dict[str, str] | None = None) -> tuple[int, dict[str, object]]:
        connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=3)
        request_headers = {"Host": "127.0.0.1:8765", **(headers or {})}
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        payload = json.loads(response.read())
        connection.close()
        return response.status, payload

    def test_upload_is_private_and_deleted_after_success(self) -> None:
        raw = b'127.0.0.1 - frank [10/Oct/2000:13:55:36 -0700] "GET /private HTTP/1.0" 200 12\n'
        status_code, payload = self.request(
            "POST",
            "/api/analyze?mode=compare",
            raw,
            {"Content-Type": "application/octet-stream", "Origin": "http://127.0.0.1:8765"},
        )
        self.assertEqual(status_code, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(StubHandler.observed_body, raw)
        self.assertEqual(StubHandler.observed_mode, "compare")
        self.assertEqual(StubHandler.observed_permissions, 0o600)
        self.assertNotIn("/private", json.dumps(payload))
        self.assertEqual(list(server.RUNTIME_ROOT.glob("upload-*.log")), [])

    def test_rejects_untrusted_browser_origin_before_upload(self) -> None:
        status_code, payload = self.request(
            "POST",
            "/api/analyze",
            b"secret",
            {"Content-Type": "application/octet-stream", "Origin": "https://example.invalid"},
        )
        self.assertEqual(status_code, 403)
        self.assertEqual(payload["error"], "untrusted_origin")
        self.assertFalse(server.RUNTIME_ROOT.exists())

    def test_rejects_oversized_content_length_before_upload(self) -> None:
        status_code, payload = self.request(
            "POST",
            "/api/analyze",
            None,
            {"Content-Type": "application/octet-stream", "Content-Length": str(server.MAX_UPLOAD_BYTES + 1)},
        )
        self.assertEqual(status_code, 413)
        self.assertEqual(payload["error"], "upload_too_large")
        self.assertFalse(server.RUNTIME_ROOT.exists())

    def test_allows_only_one_upload_at_a_time(self) -> None:
        self.assertTrue(server.ANALYSIS_LOCK.acquire(blocking=False))
        try:
            status_code, payload = self.request(
                "POST",
                "/api/analyze",
                b"",
                {"Content-Type": "application/octet-stream"},
            )
        finally:
            server.ANALYSIS_LOCK.release()
        self.assertEqual(status_code, 429)
        self.assertEqual(payload["error"], "analysis_busy")

    def test_rejects_untrusted_host_and_static_traversal(self) -> None:
        untrusted_status, untrusted = self.request("GET", "/", headers={"Host": "attacker.invalid"})
        traversal_status, traversal = self.request("GET", "/../README.md")
        self.assertEqual(untrusted_status, 400)
        self.assertEqual(untrusted["error"], "untrusted_host")
        self.assertEqual(traversal_status, 404)
        self.assertEqual(traversal["error"], "not_found")


if __name__ == "__main__":
    unittest.main()
