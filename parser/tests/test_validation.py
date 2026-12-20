"""Тесты контракта данных (JSON Schema + смысловые инварианты)."""
from __future__ import annotations

import copy
import json
import unittest

from helpers import GOLDEN_DIR, SCHEMA_PATH, make_entry, make_week

from kti_schedule.pdf_parser import PARSER_VERSION
from kti_schedule.state import publish_document, empty_state
from kti_schedule.validation import (
    ValidationError,
    assert_valid_document,
    validate_document,
    validate_week,
)


def base_doc():
    state = empty_state()
    state.update(
        {
            "generatedAt": "2026-12-20T12:00:00Z",
            "lastSourceCheckAt": "2026-12-20T12:00:00Z",
            "lastSuccessfulSourceCheckAt": "2026-12-20T12:00:00Z",
            "status": "ACTIVE_CREATED",
            "sourceStatus": "OK",
            "message": "Сохранено расписание.",
            "active": make_week(),
            "next": None,
        }
    )
    return publish_document(state)


class SchemaFileTests(unittest.TestCase):
    def test_schema_is_valid_json_and_mentions_required_fields(self):
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        required = set(schema["required"])
        for f in (
            "schemaVersion", "parserVersion", "sourceUrl", "timezone",
            "generatedAt", "lastSourceCheckAt", "lastSuccessfulSourceCheckAt",
            "status", "active", "next",
        ):
            self.assertIn(f, required)
        entry_required = set(schema["$defs"]["entry"]["required"])
        for f in (
            "groupName", "date", "dayIndex", "dayName", "lessonNumber",
            "startTime", "endTime", "timeOriginal", "subject", "room",
            "teacher", "subgroup",
        ):
            self.assertIn(f, entry_required)


class DocumentValidationTests(unittest.TestCase):
    def test_valid_document_passes(self):
        doc = base_doc()
        self.assertEqual(validate_document(doc), [])
        assert_valid_document(doc)

    def test_wrong_schema_version_rejected(self):
        doc = base_doc()
        doc["schemaVersion"] = 2
        self.assertTrue(validate_document(doc))

    def test_wrong_timezone_rejected(self):
        doc = base_doc()
        doc["timezone"] = "UTC"
        self.assertTrue(validate_document(doc))

    def test_missing_required_field_rejected(self):
        doc = base_doc()
        del doc["lastSourceCheckAt"]
        self.assertTrue(validate_document(doc))

    def test_null_active_allowed(self):
        doc = base_doc()
        doc["active"] = None
        doc["status"] = "NO_DATA"
        doc["sourceStatus"] = "ERROR"
        doc["lastSuccessfulSourceCheckAt"] = None
        doc["message"] = "Расписание ещё не загружено."
        self.assertEqual(validate_document(doc), [])

    def test_extra_field_rejected(self):
        doc = base_doc()
        doc["extra"] = 1
        self.assertTrue(validate_document(doc))

    def test_next_without_active_rejected(self):
        doc = base_doc()
        doc["active"] = None
        doc["next"] = make_week("2026-12-28", "2027-01-02")
        self.assertTrue(any("next без active" in e for e in validate_document(doc)))

    def test_overlapping_active_next_rejected(self):
        doc = base_doc()
        doc["next"] = make_week("2026-12-21", "2026-12-26")
        self.assertTrue(any("перекрываются" in e for e in validate_document(doc)))

    def test_last_success_after_check_rejected(self):
        doc = base_doc()
        doc["lastSuccessfulSourceCheckAt"] = "2026-12-20T13:00:00Z"
        self.assertTrue(validate_document(doc))

    def test_golden_real_week_validates(self):
        for name in ("live_2026-12-21_26.json", "previous_2026-12-14_19.json"):
            week = json.loads((GOLDEN_DIR / name).read_text(encoding="utf-8"))
            week.pop("diagnostics", None)
            self.assertEqual(validate_week(week), [], name)


class WeekValidationTests(unittest.TestCase):
    def test_wrong_weekday_rejected(self):
        week = make_week()
        week["weekStart"] = "2026-12-22"  # вторник
        self.assertTrue(any("понедельник" in e for e in validate_week(week, "w")))

    def test_sunday_entry_rejected(self):
        week = make_week(
            week_start="2026-12-21", week_end="2026-12-26",
            entries=[make_entry(date="2026-12-27", day_index=7, day_name="Воскресенье")],
        )
        self.assertTrue(validate_week(week, "w"))

    def test_day_index_mismatch_rejected(self):
        week = make_week(entries=[make_entry(date="2026-12-21", day_index=2, day_name="Вторник")])
        errors = validate_week(week, "w")
        self.assertTrue(any("dayIndex" in e for e in errors))
        self.assertTrue(any("dayName" in e for e in errors))

    def test_lesson_number_out_of_range(self):
        week = make_week(entries=[make_entry(lesson=7)])
        self.assertTrue(validate_week(week, "w"))

    def test_partial_time_rejected(self):
        week = make_week(entries=[make_entry(start="08:40", end=None)])
        self.assertTrue(validate_week(week, "w"))

    def test_unknown_time_both_null_allowed(self):
        week = make_week(entries=[make_entry(start=None, end=None, time_original="")])
        self.assertEqual(validate_week(week, "w"), [])

    def test_start_not_before_end_rejected(self):
        week = make_week(entries=[make_entry(start="10:05", end="08:40")])
        self.assertTrue(validate_week(week, "w"))

    def test_unsorted_entries_rejected(self):
        week = make_week(entries=[
            make_entry(lesson=1),
            make_entry(lesson=2, start="10:15", end="11:40", time_original="10:15-11:40"),
        ])
        week["entries"] = list(reversed(week["entries"]))
        self.assertTrue(any("отсортированы" in e for e in validate_week(week, "w")))

    def test_bad_semantic_sha_rejected(self):
        week = make_week()
        week["semanticSha256"] = "0" * 64
        self.assertTrue(any("semanticSha256" in e for e in validate_week(week, "w")))

    def test_group_missing_from_list_rejected(self):
        week = make_week(entries=[make_entry()], groups=["Б-12"])
        self.assertTrue(any("группа" in e for e in validate_week(week, "w")))

    def test_entry_id_mismatch_rejected(self):
        week = make_week()
        week["entries"][0]["entryId"] = "чужая|2026-12-21|1|"
        self.assertTrue(any("entryId" in e for e in validate_week(week, "w")))

    def test_assert_raises(self):
        with self.assertRaises(ValidationError):
            assert_valid_document({"schemaVersion": 99})


if __name__ == "__main__":
    unittest.main()
