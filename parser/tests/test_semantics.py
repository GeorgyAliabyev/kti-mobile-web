"""Тесты канонического представления, semanticSha256 и diff."""
from __future__ import annotations

import unittest

from helpers import make_entry, make_week

from kti_schedule.semantics import canonical_semantic, diff_weeks, semantic_sha256


class SemanticHashTests(unittest.TestCase):
    def test_hash_ignores_entry_and_group_order(self):
        e1 = make_entry(lesson=1, subject="История")
        e2 = make_entry(lesson=2, start="10:15", end="11:40", time_original="10:15-11:40", subject="Физика")
        w1 = make_week(entries=[e1, e2], groups=["Т-23", "Б-12"])
        w2 = make_week(entries=[dict(e2), dict(e1)], groups=["Б-12", "Т-23"])
        self.assertEqual(semantic_sha256(w1), semantic_sha256(w2))

    def test_hash_ignores_pdf_metadata_and_changed_at(self):
        w1 = make_week(pdf_sha="a" * 64, changed_at="2026-12-20T10:00:00Z")
        w2 = make_week(pdf_sha="b" * 64, changed_at="2026-12-21T10:00:00Z")
        self.assertEqual(semantic_sha256(w1), semantic_sha256(w2))

    def test_hash_changes_when_semantics_change(self):
        w1 = make_week()
        w2 = make_week(entries=[make_entry(subject="Другое")])
        self.assertNotEqual(semantic_sha256(w1), semantic_sha256(w2))

    def test_whitespace_normalization(self):
        a = make_week(entries=[make_entry(subject="История  мира")])
        b = make_week(entries=[make_entry(subject=" История мира ")])
        self.assertEqual(semantic_sha256(a), semantic_sha256(b))

    def test_canonical_semantic_excludes_pdf_fields(self):
        week = make_week()
        canon = canonical_semantic(week)
        self.assertEqual(set(canon), {"weekStart", "weekEnd", "groups", "entries"})
        self.assertNotIn("pdfSha256", canon)
        self.assertNotIn("changedAt", canon)


class DiffTests(unittest.TestCase):
    def test_identical(self):
        w = make_week()
        d = diff_weeks(w, make_week())
        self.assertTrue(d["identical"])
        self.assertEqual(d["total"], 0)
        self.assertFalse(d["groupsChanged"])

    def test_one_lesson_changed_counts_once(self):
        old = make_week(entries=[make_entry(lesson=1), make_entry(lesson=2, subject="Физика")])
        new = make_week(entries=[make_entry(lesson=1), make_entry(lesson=2, subject="Химия")])
        d = diff_weeks(old, new)
        self.assertEqual((d["added"], d["removed"], d["changed"], d["total"]), (0, 0, 1, 1))
        self.assertEqual(d["changedKeys"], ["Т-23|2026-12-21|2|"])
        self.assertFalse(d["identical"])

    def test_add_and_remove(self):
        old = make_week(entries=[make_entry(lesson=1)])
        new = make_week(entries=[make_entry(lesson=3, start="12:00", end="13:25", time_original="12:00-13:25")])
        d = diff_weeks(old, new)
        self.assertEqual((d["added"], d["removed"], d["changed"], d["total"]), (1, 1, 0, 2))
        self.assertEqual(d["addedKeys"], ["Т-23|2026-12-21|3|"])
        self.assertEqual(d["removedKeys"], ["Т-23|2026-12-21|1|"])

    def test_groups_only_change(self):
        old = make_week(entries=[make_entry()], groups=["Т-23"])
        new = make_week(entries=[make_entry()], groups=["Т-23", "Б-12"])
        d = diff_weeks(old, new)
        self.assertEqual(d["total"], 0)
        self.assertTrue(d["groupsChanged"])
        self.assertEqual(d["addedGroups"], ["Б-12"])
        self.assertEqual(d["removedGroups"], [])
        self.assertFalse(d["identical"])

    def test_duplicate_identity_suffix(self):
        old = make_week(entries=[
            make_entry(lesson=1, subject="А", subgroup="1", n=1),
            make_entry(lesson=1, subject="Б", subgroup="1", n=2),
        ])
        new = make_week(entries=[
            make_entry(lesson=1, subject="А", subgroup="1", n=1),
            make_entry(lesson=1, subject="В", subgroup="1", n=2),
        ])
        d = diff_weeks(old, new)
        self.assertEqual(d["changed"], 1)
        self.assertEqual(d["changedKeys"], ["Т-23|2026-12-21|1|1#2"])


if __name__ == "__main__":
    unittest.main()
