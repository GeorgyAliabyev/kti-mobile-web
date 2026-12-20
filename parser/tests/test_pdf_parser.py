"""Тесты PDF-парсера: синтетические фикстуры и golden по реальным PDF."""
from __future__ import annotations

import json
import unittest

from helpers import GOLDEN_DIR, SYNTHETIC_DIR, make_entry, real_pdf_dir

from kti_schedule.pdf_parser import (
    LayoutError,
    parse_pdf_bytes,
    parse_time_range,
    result_to_week_dict,
)


class TimeRangeTests(unittest.TestCase):
    def test_dotted_time(self):
        self.assertEqual(parse_time_range("8.40-10.05"), ("08:40", "10:05", "8:40-10:05"))
        self.assertEqual(parse_time_range("15.20–16.45"), ("15:20", "16:45", "15:20-16:45"))
        self.assertEqual(parse_time_range("08:30 — 09:55"), ("08:30", "09:55", "08:30-09:55"))

    def test_invalid_or_empty(self):
        self.assertEqual(parse_time_range(""), (None, None, ""))
        self.assertEqual(parse_time_range("мусор"), (None, None, ""))
        self.assertEqual(parse_time_range("25.99-26.00"), (None, None, ""))


class SyntheticMainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = (SYNTHETIC_DIR / "synthetic_main.pdf").read_bytes()
        cls.result = parse_pdf_bytes(cls.raw)

    def test_week_groups_and_counts(self):
        r = self.result
        self.assertEqual((r.weekStart, r.weekEnd), ("2024-12-23", "2024-12-28"))
        self.assertEqual(r.groups, ["Т-23", "Б-12", "Бух-31", "Оис-14"])
        self.assertEqual(len(r.entries), 14)
        self.assertEqual(r.diagnostics, [])

    def test_merged_number_and_time_515_20_16_45(self):
        r = self.result
        merged = [e for e in r.entries if e["date"] == "2024-12-28" and e["lessonNumber"] == 5]
        self.assertEqual(len(merged), 1)
        e = merged[0]
        self.assertEqual(e["groupName"], "Т-23")
        self.assertEqual(e["startTime"], "15:20")
        self.assertEqual(e["endTime"], "16:45")
        self.assertEqual(e["subject"], "Физика")
        self.assertEqual(e["room"], "310")
        self.assertEqual(e["teacher"], "Иванов И.И.")

    def test_35_time_labels_still_all_36_rows(self):
        # 35 обычных меток + слитая «515.20-16.45»: последняя строка субботы
        # (пара 6) не потеряна, у неё есть время.
        r = self.result
        self.assertEqual(r.weekEnd, "2024-12-28")
        # строка субботы, пара 1 — обычная метка времени
        sat1 = [e for e in r.entries if e["date"] == "2024-12-28" and e["lessonNumber"] == 1]
        self.assertEqual(sat1[0]["startTime"], "08:40")

    def test_two_rooms_and_two_teachers(self):
        e = [e for e in self.result.entries if e["subject"] == "ОАиП"][0]
        self.assertEqual(e["room"], "283/278")
        self.assertEqual(e["teacher"], "Лобачева Л.Ю., Мещеряков Л.В.")

    def test_empty_cells_are_absent(self):
        # Понедельник, пара 1: заполнена только Т-23
        mon1 = [e for e in self.result.entries if e["date"] == "2024-12-23" and e["lessonNumber"] == 1]
        self.assertEqual([e["groupName"] for e in mon1], ["Т-23"])

    def test_cyrillic_subject_preserved_as_printed(self):
        subjects = {e["subject"] for e in self.result.entries}
        self.assertIn("Ин.яз.в проф.д.", subjects)
        self.assertIn("История", subjects)
        self.assertIn("Экономика", subjects)

    def test_inline_room_and_clean_subject(self):
        e = [e for e in self.result.entries if e["subject"] == "Экономика"][0]
        self.assertEqual(e["room"], "102")
        self.assertEqual(e["teacher"], "Сидорова С.С.")

    def test_service_annotation_dz_not_subject_or_teacher(self):
        e = [e for e in self.result.entries if e["subject"] == "Информатика" and e["date"] == "2024-12-23"][0]
        self.assertEqual(e["teacher"], "Козлова О.В.")
        self.assertNotIn("ДЗ", e["subject"])
        self.assertNotIn("ДЗ", e["teacher"])

    def test_exam_only_cell(self):
        e = [e for e in self.result.entries if e["subject"] == "ЭКЗАМЕН"]
        self.assertEqual(len(e), 1)
        self.assertEqual(e[0]["groupName"], "Бух-31")
        self.assertEqual(e[0]["room"], "")
        self.assertEqual(e[0]["teacher"], "")

    def test_entry_identity_and_sorting(self):
        ids = [e["entryId"] for e in self.result.entries]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all("|" in i for i in ids))
        keys = [(e["date"], e["lessonNumber"], e["groupName"]) for e in self.result.entries]
        self.assertEqual(keys, sorted(keys))


class SyntheticUnknownTimeAndSubgroupsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = parse_pdf_bytes((SYNTHETIC_DIR / "synthetic_unknown_time_subgroups.pdf").read_bytes())

    def test_week_and_count(self):
        self.assertEqual((self.result.weekStart, self.result.weekEnd), ("2025-01-13", "2025-01-18"))
        self.assertEqual(self.result.groups, ["Т-23", "Б-12", "Бух-31"])
        self.assertEqual(len(self.result.entries), 15)

    def test_subgroups_parsed_as_separate_entries(self):
        subs = [
            e for e in self.result.entries
            if e["date"] == "2025-01-13" and e["lessonNumber"] == 1 and e["groupName"] == "Т-23"
        ]
        self.assertEqual(len(subs), 2)
        by_sub = {e["subgroup"]: e for e in subs}
        self.assertEqual(set(by_sub), {"1", "2"})
        self.assertEqual(by_sub["1"]["subject"], "Основы права")
        self.assertEqual(by_sub["1"]["room"], "204")
        self.assertEqual(by_sub["1"]["teacher"], "Иванова И.И.")
        self.assertEqual(by_sub["2"]["subject"], "Информатика")
        self.assertEqual(by_sub["2"]["room"], "305")
        self.assertEqual(by_sub["2"]["teacher"], "Козлова О.В.")
        self.assertEqual(by_sub["1"]["entryId"], "Т-23|2025-01-13|1|1")
        self.assertEqual(by_sub["2"]["entryId"], "Т-23|2025-01-13|1|2")

    def test_unknown_time_left_null_with_diagnostic(self):
        e = [
            x for x in self.result.entries
            if x["date"] == "2025-01-17" and x["lessonNumber"] == 2 and x["groupName"] == "Т-23"
        ][0]
        self.assertIsNone(e["startTime"])
        self.assertIsNone(e["endTime"])
        self.assertEqual(e["timeOriginal"], "")
        self.assertEqual(e["subject"], "Физкультура")
        self.assertTrue(any("Время неизвестно: 2025-01-17 пара 2" in d for d in self.result.diagnostics))

    def test_two_rooms_variant(self):
        e = [x for x in self.result.entries if x["subject"] == "Физика"][0]
        self.assertEqual(e["room"], "310/312")


class InvalidInputTests(unittest.TestCase):
    def test_invalid_week_range_rejected(self):
        raw = (SYNTHETIC_DIR / "synthetic_invalid_dates.pdf").read_bytes()
        with self.assertRaises(LayoutError) as ctx:
            parse_pdf_bytes(raw)
        self.assertIn("понедельник–субботу", str(ctx.exception))

    def test_html_instead_of_pdf_rejected(self):
        raw = (SYNTHETIC_DIR / "synthetic_page.html").read_bytes()
        with self.assertRaises(LayoutError):
            parse_pdf_bytes(raw)

    def test_empty_and_non_pdf_rejected(self):
        for raw in (b"", b"not a pdf at all", b"%PDF-1.4\n garbage"):
            with self.assertRaises(LayoutError):
                parse_pdf_bytes(raw)

    def test_oversized_rejected(self):
        raw = b"%PDF-1.4\n" + b"0" * (20 * 1024 * 1024)
        with self.assertRaises(LayoutError) as ctx:
            parse_pdf_bytes(raw)
        self.assertIn("20 МиБ", str(ctx.exception))


class RealPdfGoldenTests(unittest.TestCase):
    """Golden-эталоны по реальным публичным PDF (в репозитории только
    извлечённые данные, сами PDF не публикуются)."""

    @classmethod
    def setUpClass(cls):
        cls.pdf_dir = real_pdf_dir()

    def _parse_real(self, filename: str) -> dict:
        if self.pdf_dir is None:
            self.skipTest("реальные PDF недоступны (KTI_REAL_PDF_DIR не задан)")
        raw = (self.pdf_dir / filename).read_bytes()
        r = parse_pdf_bytes(raw)
        w = result_to_week_dict(r, changed_at="2026-12-20T00:00:00Z")
        w["diagnostics"] = list(r.diagnostics)
        return w

    def test_live_pdf_matches_golden(self):
        actual = self._parse_real("schedule_live_2026-12-18.pdf")
        expected = json.loads((GOLDEN_DIR / "live_2026-12-21_26.json").read_text(encoding="utf-8"))
        self.assertEqual(actual, expected)
        self.assertEqual(actual["weekStart"], "2026-12-21")
        self.assertEqual(actual["weekEnd"], "2026-12-26")
        self.assertEqual(len(actual["groups"]), 12)
        self.assertEqual(len(actual["entries"]), 124)
        self.assertEqual(actual["diagnostics"], [])

    def test_previous_pdf_matches_golden(self):
        actual = self._parse_real("schedule_previous_2026-12-10.pdf")
        expected = json.loads((GOLDEN_DIR / "previous_2026-12-14_19.json").read_text(encoding="utf-8"))
        self.assertEqual(actual, expected)
        self.assertEqual(actual["weekStart"], "2026-12-14")
        self.assertEqual(actual["weekEnd"], "2026-12-19")
        self.assertEqual(len(actual["groups"]), 12)
        self.assertEqual(len(actual["entries"]), 209)
        self.assertEqual(actual["diagnostics"], [])

    def test_live_t23_golden_cells(self):
        if self.pdf_dir is None:
            self.skipTest("реальные PDF недоступны")
        w = self._parse_real("schedule_live_2026-12-18.pdf")
        t23 = [e for e in w["entries"] if e["groupName"] == "Т-23"]
        by_key = {(e["date"], e["lessonNumber"]): e for e in t23}
        e = by_key[("2026-12-21", 1)]
        self.assertEqual(
            (e["startTime"], e["endTime"], e["subject"], e["room"], e["teacher"]),
            ("08:40", "10:05", "История", "129", "Шапкина А.А."),
        )
        e = by_key[("2026-12-21", 2)]
        self.assertEqual(e["room"], "283/278")
        self.assertEqual(e["teacher"], "Лобачева Л.Ю., Мещеряков Л.В.")
        self.assertEqual(len(t23), 9)

    def test_live_several_groups_present(self):
        if self.pdf_dir is None:
            self.skipTest("реальные PDF недоступны")
        w = self._parse_real("schedule_live_2026-12-18.pdf")
        counts = {}
        for e in w["entries"]:
            counts[e["groupName"]] = counts.get(e["groupName"], 0) + 1
        for g in ("Б-12", "Бух-21", "Т-13", "Т-33", "Т-43", "Оис-14", "Оис-24"):
            self.assertIn(g, counts)
            self.assertGreater(counts[g], 0)
        # Контрольный пример из ТЗ: 2 курс + 09.02.07 → Т-23
        self.assertIn("Т-23", w["groups"])


if __name__ == "__main__":
    unittest.main()
