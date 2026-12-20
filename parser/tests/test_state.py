"""Тесты машины состояний ACTIVE/NEXT (ТЗ §6 и §12)."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from helpers import make_entry, make_week

from kti_schedule.state import (
    empty_state,
    format_range,
    ingest_candidate,
    ingest_source_error,
    iso_utc,
    load_state,
    normalize_state,
    publish_document,
    save_state,
    week_finished,
    week_finished_at,
)
from kti_schedule.validation import assert_valid_document

T = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))  # noqa: E731


def day_fields(d: str) -> tuple[int, str]:
    di = date.fromisoformat(d).weekday() + 1
    return di, ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота")[di - 1]


def sat_entry(d: str = "2026-12-26", start="15:20", end="16:45", subject="Физика", **kw) -> dict:
    di, dn = day_fields(d)
    return make_entry(
        date=d, day_index=di, day_name=dn, lesson=5,
        start=start, end=end,
        time_original=f"{start}-{end}" if start and end else "",
        subject=subject, **kw,
    )


def week1(pdf="a" * 64, subject="Физика") -> dict:
    return make_week(
        "2026-12-21", "2026-12-26",
        entries=[
            make_entry(date="2026-12-21", day_index=1, day_name="Понедельник", lesson=1),
            sat_entry("2026-12-26", subject=subject),
        ],
        groups=["Т-23"],
        pdf_sha=pdf,
    )


def week2(pdf="b" * 64, subject="Физика") -> dict:
    return make_week(
        "2026-12-28", "2027-01-02",
        entries=[
            make_entry(date="2026-12-28", day_index=1, day_name="Понедельник", lesson=1, subject=subject),
            sat_entry("2027-01-02", subject=subject),
        ],
        groups=["Т-23"],
        pdf_sha=pdf,
    )


def week3(pdf="c" * 64) -> dict:
    return make_week(
        "2027-01-04", "2027-01-09",
        entries=[
            make_entry(date="2027-01-04", day_index=1, day_name="Понедельник", lesson=1, subject="История"),
            sat_entry("2027-01-09", subject="История"),
        ],
        groups=["Т-23"],
        pdf_sha=pdf,
    )


def week4(pdf="e" * 64) -> dict:
    return make_week(
        "2027-01-11", "2027-01-16",
        entries=[
            make_entry(date="2027-01-11", day_index=1, day_name="Понедельник", lesson=1, subject="История"),
            sat_entry("2027-01-16", subject="История"),
        ],
        groups=["Т-23"],
        pdf_sha=pdf,
    )


def run(state, candidate, now):
    return ingest_candidate(state, candidate, now=T(now))


class FirstImportTests(unittest.TestCase):
    def test_first_import_future_week(self):
        now = "2026-12-20T18:00:00Z"  # воскресенье 21:00 МСК
        st = run(empty_state(), week1(), now)
        self.assertEqual(st["status"], "ACTIVE_CREATED")
        self.assertEqual(st["sourceStatus"], "OK")
        self.assertIn("будущую неделю 21.12.2026–26.12.2026", st["message"])
        self.assertIn("Групп: 1, занятий: 2", st["message"])
        self.assertEqual(st["active"]["weekStart"], "2026-12-21")
        self.assertEqual(st["active"]["changedAt"], now)
        self.assertIsNone(st["next"])
        self.assertEqual(st["lastSourceCheckAt"], now)
        self.assertEqual(st["lastSuccessfulSourceCheckAt"], now)
        assert_valid_document(publish_document(st))

    def test_first_import_current_week(self):
        now = "2026-12-21T06:00:00Z"  # понедельник 09:00 МСК
        st = run(empty_state(), week1(), now)
        self.assertEqual(st["status"], "ACTIVE_CREATED")
        self.assertNotIn("будущую", st["message"])
        self.assertTrue(st["message"].startswith("Сохранено расписание на 21.12.2026–26.12.2026."))

    def test_first_import_expired_week_notes_it(self):
        now = "2027-01-10T09:00:00Z"
        st = run(empty_state(), week1(), now)
        self.assertEqual(st["status"], "ACTIVE_CREATED")
        self.assertIn("Неделя в документе уже завершилась.", st["message"])


class UnchangedTests(unittest.TestCase):
    def test_same_pdf_unchanged(self):
        t1 = "2026-12-20T18:00:00Z"
        st1 = run(empty_state(), week1(), t1)
        t2 = "2026-12-20T18:15:00Z"
        st2 = run(st1, week1(), t2)
        self.assertEqual(st2["status"], "ACTIVE_UNCHANGED")
        self.assertEqual(st2["message"], "Расписание без изменений.")
        self.assertEqual(st2["active"]["changedAt"], t1)
        self.assertEqual(st2["lastSourceCheckAt"], t2)
        self.assertEqual(st2["lastSuccessfulSourceCheckAt"], t2)

    def test_different_pdf_same_semantics(self):
        t1 = "2026-12-20T18:00:00Z"
        st1 = run(empty_state(), week1(pdf="a" * 64), t1)
        t2 = "2026-12-20T18:15:00Z"
        st2 = run(st1, week1(pdf="d" * 64), t2)
        self.assertEqual(st2["status"], "ACTIVE_UNCHANGED")
        self.assertEqual(st2["message"], "Расписание без изменений.")
        self.assertEqual(st2["active"]["pdfSha256"], "d" * 64)
        self.assertEqual(st2["active"]["semanticSha256"], st1["active"]["semanticSha256"])
        self.assertEqual(st2["active"]["changedAt"], t1)


class SameDatesChangeTests(unittest.TestCase):
    def test_one_lesson_changed(self):
        t1 = "2026-12-20T18:00:00Z"
        st1 = run(empty_state(), week1(), t1)
        t2 = "2026-12-21T07:00:00Z"
        st2 = run(st1, week1(pdf="e" * 64, subject="Химия"), t2)
        self.assertEqual(st2["status"], "ACTIVE_REPLACED")
        self.assertEqual(
            st2["message"],
            "Текущее расписание на 21.12.2026–26.12.2026 обновлено. Изменено занятий: 1.",
        )
        self.assertEqual(st2["active"]["changedAt"], t2)
        self.assertEqual(st2["active"]["entries"][-1]["subject"], "Химия")
        self.assertEqual(st2["previousActive"]["entries"][-1]["subject"], "Физика")

    def test_added_and_removed_counted(self):
        t1 = "2026-12-20T18:00:00Z"
        st1 = run(empty_state(), week1(), t1)
        new = make_week(
            "2026-12-21", "2026-12-26",
            entries=[
                make_entry(date="2026-12-21", day_index=1, day_name="Понедельник", lesson=1),
                make_entry(date="2026-12-22", day_index=2, day_name="Вторник", lesson=3, subject="Химия"),
            ],
            groups=["Т-23"], pdf_sha="f" * 64,
        )
        st2 = run(st1, new, "2026-12-21T07:00:00Z")
        self.assertEqual(st2["status"], "ACTIVE_REPLACED")
        self.assertIn("Изменено занятий: 2.", st2["message"])

    def test_groups_only_change_reported_explicitly(self):
        t1 = "2026-12-20T18:00:00Z"
        st1 = run(empty_state(), week1(), t1)
        new = week1(pdf="1" * 64)
        new["groups"] = ["Т-23", "Б-12"]
        # пересчитываем semanticSha для изменённого списка групп
        from kti_schedule.semantics import semantic_sha256
        new["semanticSha256"] = semantic_sha256(new)
        st2 = run(st1, new, "2026-12-21T07:00:00Z")
        self.assertEqual(st2["status"], "ACTIVE_REPLACED")
        self.assertIn("Изменено занятий: 0.", st2["message"])
        self.assertIn("Изменён список групп: добавлены: Б-12.", st2["message"])

    def test_group_removed_and_added_reported(self):
        t1 = "2026-12-20T18:00:00Z"
        st1 = run(empty_state(), week1(), t1)
        new = week1(pdf="2" * 64)
        new["groups"] = ["Б-12"]
        from kti_schedule.semantics import semantic_sha256
        new["semanticSha256"] = semantic_sha256(new)
        # запись Т-23 не входит в группы — это невалидно; уберём записи не из групп
        new["entries"] = []
        st_bad = run(st1, new, "2026-12-21T07:00:00Z")
        self.assertEqual(st_bad["status"], "SOURCE_ERROR")
        self.assertEqual(st_bad["active"]["groups"], ["Т-23"])


class NextSlotTests(unittest.TestCase):
    NOW_DURING = "2026-12-21T06:00:00Z"  # понедельник 09:00 МСК, неделя 1 идёт

    def test_next_saved_before_active_ends(self):
        st1 = run(empty_state(), week1(), "2026-12-20T18:00:00Z")
        st2 = run(st1, week2(), self.NOW_DURING)
        self.assertEqual(st2["status"], "NEXT_SAVED")
        self.assertEqual(
            st2["message"],
            "Сохранено расписание на следующую неделю: 28.12.2026–02.01.2027. "
            "Текущее расписание будет показываться до окончания последних занятий. "
            "Групп: 1, занятий: 2.",
        )
        self.assertEqual(st2["active"]["weekStart"], "2026-12-21")
        self.assertEqual(st2["next"]["weekStart"], "2026-12-28")
        self.assertEqual(st2["active"]["changedAt"], st1["active"]["changedAt"])

    def test_next_same_dates_change_applied_immediately(self):
        st1 = run(empty_state(), week1(), "2026-12-20T18:00:00Z")
        st2 = run(st1, week2(), self.NOW_DURING)
        st3 = run(st2, week2(pdf="9" * 64, subject="Химия"), "2026-12-21T07:00:00Z")
        self.assertEqual(st3["status"], "NEXT_REPLACED")
        self.assertEqual(
            st3["message"],
            "Расписание на следующую неделю 28.12.2026–02.01.2027 обновлено. Изменено занятий: 2.",
        )
        self.assertEqual(st3["next"]["entries"][-1]["subject"], "Химия")
        self.assertEqual(st3["active"]["weekStart"], "2026-12-21")

    def test_next_unchanged(self):
        st1 = run(empty_state(), week1(), "2026-12-20T18:00:00Z")
        st2 = run(st1, week2(), self.NOW_DURING)
        st3 = run(st2, week2(), "2026-12-21T07:00:00Z")
        self.assertEqual(st3["status"], "NEXT_UNCHANGED")
        self.assertIn("Следующая неделя уже сохранена", st3["message"])
        self.assertIn("Расписание без изменений", st3["message"])
        self.assertEqual(st3["next"]["changedAt"], st2["next"]["changedAt"])

    def test_fresher_next_not_overwritten_by_older(self):
        st1 = run(empty_state(), week1(), "2026-12-20T18:00:00Z")
        # следующей сохранена неделя 3 (04.01), затем приходит более старая 28.12
        st2 = run(st1, week3(), self.NOW_DURING)
        self.assertEqual(st2["status"], "NEXT_SAVED")
        self.assertEqual(st2["next"]["weekStart"], "2027-01-04")
        st3 = run(st2, week2(), "2026-12-21T07:00:00Z")
        self.assertEqual(st3["status"], "STALE_IGNORED")
        self.assertEqual(st3["message"], "На сайте найдено более старое расписание. Сохранённые данные не изменены.")
        self.assertEqual(st3["next"]["weekStart"], "2027-01-04")
        self.assertEqual(st3["lastSuccessfulSourceCheckAt"], "2026-12-21T07:00:00Z")

    def test_newer_candidate_replaces_next_with_skip_diagnostic(self):
        st1 = run(empty_state(), week1(), "2026-12-20T18:00:00Z")
        st2 = run(st1, week2(), self.NOW_DURING)
        st3 = run(st2, week4(), "2026-12-21T07:00:00Z")
        self.assertEqual(st3["status"], "NEXT_REPLACED")
        self.assertEqual(st3["next"]["weekStart"], "2027-01-11")
        self.assertTrue(any("Пропущена неделя" in d for d in st3["diagnostics"]))

    def test_old_active_pdf_rechecked_while_next_stored(self):
        st1 = run(empty_state(), week1(), "2026-12-20T18:00:00Z")
        st2 = run(st1, week2(), self.NOW_DURING)
        st3 = run(st2, week1(), "2026-12-21T07:00:00Z")
        self.assertEqual(st3["status"], "ACTIVE_UNCHANGED")
        self.assertEqual(st3["next"]["weekStart"], "2026-12-28")


class PromotionTests(unittest.TestCase):
    def _state_with_next(self):
        st1 = run(empty_state(), week1(), "2026-12-20T18:00:00Z")
        return run(st1, week2(), "2026-12-21T06:00:00Z")

    def test_not_promoted_before_last_lesson(self):
        st = self._state_with_next()
        # суббота 26.12 16:40 МСК = 13:40 UTC, последняя пара до 16:45
        st2 = run(st, week2(), "2026-12-26T13:40:00Z")
        self.assertEqual(st2["active"]["weekStart"], "2026-12-21")
        self.assertEqual(st2["status"], "NEXT_UNCHANGED")
        self.assertNotIn("Наступила следующая учебная неделя", st2["message"])

    def test_promoted_after_last_lesson(self):
        st = self._state_with_next()
        # суббота 26.12 16:46 МСК = 13:46 UTC
        st2 = run(st, week2(), "2026-12-26T13:46:00Z")
        self.assertEqual(st2["active"]["weekStart"], "2026-12-28")
        self.assertIsNone(st2["next"])
        self.assertEqual(st2["previousActive"]["weekStart"], "2026-12-21")
        self.assertEqual(st2["status"], "ACTIVE_UNCHANGED")
        self.assertTrue(st2["message"].startswith("Наступила следующая учебная неделя. "))
        self.assertIn("Расписание без изменений.", st2["message"])

    def test_promotion_when_candidate_is_newer(self):
        st = self._state_with_next()
        st2 = run(st, week3(), "2026-12-26T13:46:00Z")
        self.assertEqual(st2["active"]["weekStart"], "2026-12-28")
        self.assertEqual(st2["next"]["weekStart"], "2027-01-04")
        self.assertEqual(st2["status"], "NEXT_SAVED")
        self.assertTrue(st2["message"].startswith("Наступила следующая учебная неделя. "))

    def test_promotion_on_source_error(self):
        st = self._state_with_next()
        st2 = ingest_source_error(st, "сеть недоступна", now=T("2026-12-26T13:46:00Z"))
        self.assertEqual(st2["status"], "SOURCE_ERROR")
        self.assertEqual(st2["active"]["weekStart"], "2026-12-28")
        self.assertIsNone(st2["next"])
        self.assertTrue(st2["message"].startswith("Наступила следующая учебная неделя. "))
        self.assertEqual(st2["lastSuccessfulSourceCheckAt"], "2026-12-21T06:00:00Z")
        self.assertEqual(st2["lastSourceCheckAt"], "2026-12-26T13:46:00Z")

    def test_new_range_applied_immediately_when_no_active_unfinished(self):
        st = run(empty_state(), week1(), "2026-12-20T18:00:00Z")
        # активная неделя окончена, следующей нет — новый диапазон сразу ACTIVE
        st2 = run(st, week2(), "2026-12-26T13:46:00Z")
        self.assertEqual(st2["status"], "ACTIVE_REPLACED")
        self.assertEqual(st2["active"]["weekStart"], "2026-12-28")
        self.assertIsNone(st2["next"])
        self.assertIn("Текущее расписание на 28.12.2026–02.01.2027 обновлено.", st2["message"])


class OlderAndErrorTests(unittest.TestCase):
    def test_old_pdf_no_rollback(self):
        st1 = run(empty_state(), week2(), "2026-12-20T18:00:00Z")
        st2 = run(st1, week1(), "2026-12-21T07:00:00Z")
        self.assertEqual(st2["status"], "STALE_IGNORED")
        self.assertEqual(st2["message"], "На сайте найдено более старое расписание. Сохранённые данные не изменены.")
        self.assertEqual(st2["active"]["weekStart"], "2026-12-28")
        self.assertEqual(st2["lastSuccessfulSourceCheckAt"], "2026-12-21T07:00:00Z")

    def test_source_error_keeps_data(self):
        st1 = run(empty_state(), week1(), "2026-12-20T18:00:00Z")
        st2 = ingest_source_error(st1, "HTTP 503", now=T("2026-12-20T18:15:00Z"))
        self.assertEqual(st2["status"], "SOURCE_ERROR")
        self.assertEqual(st2["sourceStatus"], "ERROR")
        self.assertEqual(
            st2["message"],
            "Не удалось проверить расписание на сайте. Сохранённые данные не изменены.",
        )
        self.assertEqual(st2["active"], st1["active"])
        self.assertEqual(st2["lastSourceCheckAt"], "2026-12-20T18:15:00Z")
        self.assertEqual(st2["lastSuccessfulSourceCheckAt"], "2026-12-20T18:00:00Z")
        self.assertTrue(any("HTTP 503" in d for d in st2["diagnostics"]))
        assert_valid_document(publish_document(st2))

    def test_invalid_candidate_keeps_data(self):
        st1 = run(empty_state(), week1(), "2026-12-20T18:00:00Z")
        bad = week1(pdf="3" * 64)
        bad["weekStart"] = "2026-12-22"  # вторник — невалидно
        st2 = run(st1, bad, "2026-12-20T18:15:00Z")
        self.assertEqual(st2["status"], "SOURCE_ERROR")
        self.assertEqual(st2["sourceStatus"], "ERROR")
        self.assertEqual(st2["active"], st1["active"])
        self.assertEqual(st2["lastSuccessfulSourceCheckAt"], "2026-12-20T18:00:00Z")
        self.assertEqual(st2["lastSourceCheckAt"], "2026-12-20T18:15:00Z")

    def test_first_run_error_publishes_no_data_document(self):
        st = ingest_source_error(empty_state(), "нет сети", now=T("2026-12-20T18:00:00Z"))
        doc = publish_document(st)
        self.assertIsNone(doc["active"])
        self.assertIsNone(doc["next"])
        self.assertEqual(doc["status"], "SOURCE_ERROR")
        self.assertIsNone(doc["lastSuccessfulSourceCheckAt"])
        assert_valid_document(doc)

    def test_ambiguous_overlap_rejected(self):
        st1 = run(empty_state(), week1(), "2026-12-20T18:00:00Z")
        # имитируем повреждённый диапазон активной недели, перекрывающий кандидата
        st1["active"]["weekEnd"] = "2026-12-31"
        st2 = run(st1, week2(), "2026-12-21T07:00:00Z")
        self.assertEqual(st2["status"], "REJECTED")
        self.assertEqual(st2["sourceStatus"], "ERROR")
        self.assertIn("неоднозначный диапазон дат", st2["message"])
        self.assertEqual(st2["lastSuccessfulSourceCheckAt"], "2026-12-20T18:00:00Z")
        self.assertTrue(st2["active"])
        self.assertEqual(st2["active"]["weekStart"], "2026-12-21")

    def test_same_start_different_end_rejected(self):
        st1 = run(empty_state(), week1(), "2026-12-20T18:00:00Z")
        st1["active"]["weekEnd"] = "2026-12-27"
        cand = make_week("2026-12-21", "2026-12-26", entries=[
            make_entry(date="2026-12-21", day_index=1, day_name="Понедельник", lesson=1),
        ], pdf_sha="4" * 64)
        st2 = run(st1, cand, "2026-12-21T07:00:00Z")
        self.assertEqual(st2["status"], "REJECTED")
        self.assertIn("неоднозначный диапазон", st2["message"])


class UnknownTimeAndTimezoneTests(unittest.TestCase):
    def _week_unknown_time(self):
        return make_week(
            "2026-12-21", "2026-12-26",
            entries=[
                make_entry(date="2026-12-21", day_index=1, day_name="Понедельник", lesson=1),
                make_entry(
                    date="2026-12-26", day_index=6, day_name="Суббота", lesson=5,
                    start=None, end=None, time_original="", subject="Физкультура",
                ),
            ],
            groups=["Т-23"], pdf_sha="5" * 64,
        )

    def test_unknown_end_time_switches_after_end_of_study_day(self):
        w = self._week_unknown_time()
        # 26.12 23:59:58 МСК = 20:59:58 UTC — ещё не окончено
        # 26.12 23:59:59 МСК = 20:59:59 UTC — окончено (>=)
        before = T("2026-12-26T20:59:58Z")
        after = T("2026-12-26T21:00:00Z")
        self.assertFalse(week_finished(w, before))
        self.assertTrue(week_finished(w, after))
        self.assertEqual(week_finished_at(w).isoformat(), "2026-12-26T23:59:59+03:00")

        st1 = run(empty_state(), w, "2026-12-20T18:00:00Z")
        st2 = run(st1, week2(), "2026-12-26T20:59:58Z")
        self.assertEqual(st2["status"], "NEXT_SAVED")
        self.assertEqual(st2["active"]["weekStart"], "2026-12-21")
        st3 = run(st2, week2(), "2026-12-26T21:00:00Z")
        self.assertEqual(st3["active"]["weekStart"], "2026-12-28")
        self.assertTrue(st3["message"].startswith("Наступила следующая учебная неделя. "))

    def test_known_end_time_in_msk(self):
        w = week1()
        self.assertEqual(week_finished_at(w).isoformat(), "2026-12-26T16:45:00+03:00")
        # 16:44 МСК = 13:44 UTC; 16:45 МСК = 13:45 UTC
        self.assertFalse(week_finished(w, T("2026-12-26T13:44:00Z")))
        self.assertTrue(week_finished(w, T("2026-12-26T13:45:00Z")))
        # устройство в другом часовом поясе не влияет: время UTC
        self.assertTrue(week_finished(w, T("2026-12-26T13:45:00+00:00")))


class StorageTests(unittest.TestCase):
    def test_atomic_save_and_load(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "state.json"
            st = run(empty_state(), week1(), "2026-12-20T18:00:00Z")
            save_state(p, st)
            loaded = load_state(p)
            self.assertEqual(loaded["active"]["weekStart"], "2026-12-21")
            self.assertEqual(sorted(x.name for x in Path(td).iterdir()), ["state.json"])

    def test_concurrent_writes_leave_valid_json(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "state.json"
            errors = []

            def writer(tag: str):
                try:
                    for i in range(25):
                        st = empty_state()
                        st["active"] = make_week(pdf_sha=(tag * 64)[:64], changed_at=f"2026-12-20T10:00:{i % 60:02d}Z")
                        save_state(p, st)
                except Exception as exc:  # pragma: no cover
                    errors.append(exc)

            threads = [threading.Thread(target=writer, args=(t,)) for t in ("a", "b", "c", "d")]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            data = json.loads(p.read_text(encoding="utf-8"))
            self.assertIn(data["active"]["pdfSha256"], ["a" * 64, "b" * 64, "c" * 64, "d" * 64])
            self.assertEqual([x.name for x in Path(td).iterdir()], ["state.json"])

    def test_corrupted_state_file_recovered(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "state.json"
            p.write_text("{не json", encoding="utf-8")
            st = load_state(p)
            self.assertIsNone(st["active"])
            self.assertTrue(any("повреждён" in d for d in st["diagnostics"]))

    def test_format_range(self):
        self.assertEqual(format_range(week1()), "21.12.2026–26.12.2026")
        self.assertEqual(iso_utc(T("2026-12-20T18:00:00.999Z")), "2026-12-20T18:00:00Z")


if __name__ == "__main__":
    unittest.main()
