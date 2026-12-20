"""Тесты конвейера: CLI, прогресс, атомарность, сохранение данных при ошибках."""
from __future__ import annotations

import io
import json
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from helpers import SYNTHETIC_DIR

from kti_schedule import fetch as fetch_mod
from kti_schedule.pipeline import ProgressReporter, run_pipeline
from kti_schedule.state import publish_document
from kti_schedule.validation import validate_document

MAIN_PDF = SYNTHETIC_DIR / "synthetic_main.pdf"
HTML_PAGE = SYNTHETIC_DIR / "synthetic_page.html"
NOW = datetime.fromisoformat("2024-12-22T09:00:00+00:00")


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.dir = Path(self.td.name)
        self.state = self.dir / "state.json"
        self.out = self.dir / "public" / "schedule.json"

    def tearDown(self):
        self.td.cleanup()

    def _run(self, **kw):
        reporter = ProgressReporter(interval=30.0, stream=io.StringIO())
        defaults = dict(state_path=self.state, out_path=self.out, pdf_path=MAIN_PDF, now=NOW, progress=reporter)
        defaults.update(kw)
        return run_pipeline(**defaults)

    def test_first_run_creates_state_and_valid_document(self):
        st, doc, code = self._run()
        self.assertEqual(code, 0)
        self.assertTrue(self.state.exists())
        self.assertTrue(self.out.exists())
        self.assertEqual(validate_document(doc), [])
        self.assertEqual(doc["status"], "ACTIVE_CREATED")
        self.assertEqual(doc["active"]["weekStart"], "2024-12-23")
        self.assertEqual(len(doc["active"]["entries"]), 14)
        self.assertEqual(doc["lastSourceCheckAt"], "2024-12-22T09:00:00Z")
        on_disk = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual(on_disk, doc)
        state_disk = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertIn("previousActive", state_disk)
        self.assertNotIn("previousActive", on_disk)

    def test_second_run_unchanged(self):
        st1, doc1, _ = self._run()
        st2, doc2, code = self._run(
            now=datetime.fromisoformat("2024-12-22T09:15:00+00:00")
        )
        self.assertEqual(code, 0)
        self.assertEqual(doc2["status"], "ACTIVE_UNCHANGED")
        self.assertEqual(doc2["message"], "Расписание без изменений.")
        self.assertEqual(doc2["active"]["changedAt"], doc1["active"]["changedAt"])
        self.assertEqual(doc2["lastSourceCheckAt"], "2024-12-22T09:15:00Z")
        self.assertEqual(doc2["lastSuccessfulSourceCheckAt"], "2024-12-22T09:15:00Z")
        self.assertEqual(validate_document(doc2), [])

    def test_invalid_pdf_keeps_data(self):
        st1, doc1, _ = self._run()
        st2, doc2, code = self._run(
            pdf_path=HTML_PAGE,
            now=datetime.fromisoformat("2024-12-22T09:15:00+00:00"),
        )
        self.assertEqual(code, 0)
        self.assertEqual(doc2["status"], "SOURCE_ERROR")
        self.assertEqual(doc2["sourceStatus"], "ERROR")
        self.assertEqual(doc2["active"], doc1["active"])
        self.assertEqual(doc2["lastSuccessfulSourceCheckAt"], doc1["lastSuccessfulSourceCheckAt"])
        self.assertGreater(doc2["lastSourceCheckAt"], doc1["lastSourceCheckAt"])
        self.assertEqual(validate_document(doc2), [])
        on_disk = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual(on_disk["active"]["entries"], doc1["active"]["entries"])

    def test_missing_local_pdf_keeps_data(self):
        st1, doc1, _ = self._run()
        st2, doc2, code = self._run(pdf_path=self.dir / "nope.pdf")
        self.assertEqual(code, 0)
        self.assertEqual(doc2["status"], "SOURCE_ERROR")
        self.assertEqual(doc2["active"], doc1["active"])

    def test_fetch_failure_keeps_data(self):
        st1, doc1, _ = self._run()
        patches = [
            mock.patch.object(fetch_mod, "CONNECT_TIMEOUT", 0.3),
            mock.patch.object(fetch_mod, "READ_TIMEOUT", 0.3),
            mock.patch.object(fetch_mod, "FULL_GET_DEADLINE", 0.3),
            mock.patch.object(fetch_mod, "BACKOFF_BASE", 0.01),
            mock.patch.object(fetch_mod, "MAX_BACKOFF", 0.02),
            mock.patch.object(fetch_mod, "RETRIES_PER_STAGE", 1),
        ]
        for p in patches:
            p.start()
        try:
            st2, doc2, code = self._run(
                pdf_path=None, urls=("http://127.0.0.1:1/schedule.pdf",)
            )
        finally:
            for p in reversed(patches):
                p.stop()
        self.assertEqual(code, 0)
        self.assertEqual(doc2["status"], "SOURCE_ERROR")
        self.assertEqual(doc2["active"], doc1["active"])
        self.assertEqual(validate_document(doc2), [])

    def test_write_error_keeps_old_state(self):
        st1, doc1, _ = self._run()
        state_before = self.state.read_bytes()
        out_before = self.out.read_bytes()
        # путь публикации — существующий каталог: запись невозможна
        bad_out = self.dir / "as_dir"
        bad_out.mkdir()
        with mock.patch("sys.stderr", new=io.StringIO()):
            st2, doc2, code = self._run(out_path=bad_out)
        self.assertEqual(code, 1)
        self.assertEqual(self.state.read_bytes(), state_before)
        self.assertEqual(self.out.read_bytes(), out_before)

    def test_first_run_fetch_failure_publishes_valid_no_data(self):
        patches = [
            mock.patch.object(fetch_mod, "CONNECT_TIMEOUT", 0.3),
            mock.patch.object(fetch_mod, "READ_TIMEOUT", 0.3),
            mock.patch.object(fetch_mod, "FULL_GET_DEADLINE", 0.3),
            mock.patch.object(fetch_mod, "BACKOFF_BASE", 0.01),
            mock.patch.object(fetch_mod, "MAX_BACKOFF", 0.02),
            mock.patch.object(fetch_mod, "RETRIES_PER_STAGE", 1),
        ]
        for p in patches:
            p.start()
        try:
            st, doc, code = self._run(
                pdf_path=None, urls=("http://127.0.0.1:1/schedule.pdf",)
            )
        finally:
            for p in reversed(patches):
                p.stop()
        self.assertEqual(code, 0)
        self.assertIsNone(doc["active"])
        self.assertEqual(doc["status"], "SOURCE_ERROR")
        self.assertIsNone(doc["lastSuccessfulSourceCheckAt"])
        self.assertEqual(validate_document(doc), [])


class ProgressReporterTests(unittest.TestCase):
    def test_line_contains_stage_elapsed_bytes_and_speed(self):
        stream = io.StringIO()
        rep = ProgressReporter(interval=30.0, stream=stream)
        rep.started = time.monotonic() - 65.0
        rep.stage_started = time.monotonic() - 10.0
        rep.stage = "загрузка PDF с сайта"
        rep.downloaded = 12000
        rep.total = 616056
        line = rep._line()
        self.assertIn("[КТИ] 00:01:05", line)
        self.assertIn("этап: загрузка PDF с сайта", line)
        self.assertIn("12000/616056 байт (1%)", line)
        self.assertIn("КБ/с", line)

    def test_periodic_emission_uses_separate_lines(self):
        stream = io.StringIO()
        rep = ProgressReporter(interval=1.0, stream=stream)
        rep.stage = "ожидание"
        rep.start()
        try:
            time.sleep(1.15)
        finally:
            rep.stop()
        lines = [ln for ln in stream.getvalue().splitlines() if ln.strip()]
        self.assertGreaterEqual(len(lines), 1)
        self.assertTrue(all(ln.startswith("[КТИ] ") for ln in lines))
        self.assertIn("этап: ожидание", lines[0])

    def test_stage_emits_line_immediately(self):
        stream = io.StringIO()
        rep = ProgressReporter(interval=30.0, stream=stream)
        rep.set_stage("разбор PDF")
        self.assertIn("этап: разбор PDF", stream.getvalue())


if __name__ == "__main__":
    unittest.main()
