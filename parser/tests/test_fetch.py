"""Тесты загрузчика PDF на локальном HTTP-сервере (тайм-ауты, Range, ошибки)."""
from __future__ import annotations

import re
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from helpers import SYNTHETIC_DIR

from kti_schedule import fetch as fetch_mod

PDF_BYTES = (SYNTHETIC_DIR / "synthetic_main.pdf").read_bytes()
HTML_BYTES = (SYNTHETIC_DIR / "synthetic_page.html").read_bytes()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # silence
        return

    def _send(self, code: int, body: bytes, ctype: str = "application/pdf", extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        path = self.path
        rng = self.headers.get("Range")
        if path == "/ok.pdf":
            if rng:
                return self._serve_range(PDF_BYTES, rng)
            return self._send(200, PDF_BYTES)
        if path == "/stall.pdf":
            if rng:
                return self._serve_range(PDF_BYTES, rng)
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(PDF_BYTES)))
            self.end_headers()
            self.wfile.write(PDF_BYTES[:100])
            self.wfile.flush()
            time.sleep(3.0)
            return
        if path == "/html":
            return self._send(200, HTML_BYTES, "text/html; charset=utf-8")
        if path == "/500":
            return self._send(500, b"error", "text/plain")
        if path == "/404":
            return self._send(404, b"not found", "text/plain")
        if path == "/empty.pdf":
            return self._send(200, b"")
        if path == "/notpdf.pdf":
            return self._send(200, b"hello, not a pdf")
        if path == "/huge.pdf":
            if rng:
                return self._send(200, b"")
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(21 * 1024 * 1024))
            self.end_headers()
            return
        if path == "/truncated.pdf":
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(PDF_BYTES)))
            self.end_headers()
            self.wfile.write(PDF_BYTES[: len(PDF_BYTES) // 2])
            self.wfile.flush()
            return
        self._send(404, b"unknown", "text/plain")

    def _serve_range(self, data: bytes, rng: str):
        m = re.match(r"bytes=(\d+)-(\d*)", rng)
        if not m:
            return self._send(416, b"")
        start = int(m.group(1))
        end = int(m.group(2)) if m.group(2) else len(data) - 1
        end = min(end, len(data) - 1)
        body = data[start:end + 1]
        self._send(
            206, body, "application/pdf",
            {"Content-Range": f"bytes {start}-{end}/{len(data)}", "Accept-Ranges": "bytes"},
        )


class FetchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.server.daemon_threads = True
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.patches = [
            mock.patch.object(fetch_mod, "CONNECT_TIMEOUT", 1.5),
            mock.patch.object(fetch_mod, "READ_TIMEOUT", 0.4),
            mock.patch.object(fetch_mod, "FULL_GET_DEADLINE", 0.6),
            mock.patch.object(fetch_mod, "BACKOFF_BASE", 0.01),
            mock.patch.object(fetch_mod, "MAX_BACKOFF", 0.02),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()

    def test_normal_get_ok(self):
        res = fetch_mod.fetch_pdf([self.base + "/ok.pdf"])
        self.assertTrue(res.ok, res.error)
        self.assertEqual(res.method, "get")
        self.assertEqual(res.pdf_bytes, PDF_BYTES)
        self.assertEqual(res.url, self.base + "/ok.pdf")

    def test_user_agent_and_no_cache_headers(self):
        captured = {}

        def fake_open(url, headers, timeout):
            captured.update(fetch_mod._headers(headers))
            raise OSError("stop")

        with mock.patch.object(fetch_mod, "_open", side_effect=fake_open):
            res = fetch_mod.fetch_pdf([self.base + "/ok.pdf"])
        self.assertFalse(res.ok)
        self.assertEqual(captured["User-Agent"], fetch_mod.USER_AGENT)
        self.assertIn("no-cache", captured["Cache-Control"].lower())
        self.assertIn("KTI-Mobile-Web", captured["User-Agent"])

    def test_stall_falls_back_to_range_chunks(self):
        progress_calls = []

        def on_progress(stage, downloaded, total):
            progress_calls.append((stage, downloaded, total))

        res = fetch_mod.fetch_pdf([self.base + "/stall.pdf"], progress=on_progress)
        self.assertTrue(res.ok, res.error)
        self.assertEqual(res.method, "range")
        self.assertEqual(res.pdf_bytes, PDF_BYTES)
        self.assertTrue(any(stage == "download" and total == len(PDF_BYTES) for stage, _, total in progress_calls))

    def test_primary_error_fails_over_to_backup(self):
        res = fetch_mod.fetch_pdf([self.base + "/500", self.base + "/ok.pdf"])
        self.assertTrue(res.ok, res.error)
        self.assertEqual(res.url, self.base + "/ok.pdf")
        self.assertTrue(any("/500" in a for a in res.attempts))

    def test_404_fails_fast(self):
        res = fetch_mod.fetch_pdf([self.base + "/404"])
        self.assertFalse(res.ok)
        self.assertTrue(res.error)

    def test_html_instead_of_pdf_rejected(self):
        res = fetch_mod.fetch_pdf([self.base + "/html"])
        self.assertFalse(res.ok)
        self.assertIsNone(res.pdf_bytes)
        self.assertTrue(any("HTML" in a for a in res.attempts), res.attempts)

    def test_empty_body_rejected(self):
        res = fetch_mod.fetch_pdf([self.base + "/empty.pdf"])
        self.assertFalse(res.ok)

    def test_non_pdf_rejected(self):
        res = fetch_mod.fetch_pdf([self.base + "/notpdf.pdf"])
        self.assertFalse(res.ok)
        self.assertTrue(any("PDF" in a or "pdf" in a for a in res.attempts))

    def test_huge_content_length_rejected(self):
        res = fetch_mod.fetch_pdf([self.base + "/huge.pdf"])
        self.assertFalse(res.ok)
        self.assertTrue(any("20 МиБ" in a for a in res.attempts), res.attempts)

    def test_truncated_body_rejected(self):
        res = fetch_mod.fetch_pdf([self.base + "/truncated.pdf"])
        self.assertFalse(res.ok)

    def test_connection_refused(self):
        res = fetch_mod.fetch_pdf(["http://127.0.0.1:1/schedule.pdf"])
        self.assertFalse(res.ok)
        self.assertIsNone(res.pdf_bytes)

    def test_default_urls_https(self):
        self.assertTrue(all(u.startswith("https://") for u in fetch_mod.DEFAULT_URLS))
        self.assertNotIn("moodle", " ".join(fetch_mod.DEFAULT_URLS).lower())


if __name__ == "__main__":
    unittest.main()
