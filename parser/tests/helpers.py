"""Общие пути и утилиты для тестов парсера/конвейера."""
from __future__ import annotations

import sys
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
PARSER_DIR = TESTS_DIR.parent
PROJECT_DIR = PARSER_DIR.parent
FIXTURES_DIR = PARSER_DIR / "fixtures"
SYNTHETIC_DIR = FIXTURES_DIR / "synthetic"
GOLDEN_DIR = FIXTURES_DIR / "golden"
SCHEMA_PATH = PARSER_DIR / "schema" / "schedule.schema.json"

if str(PARSER_DIR) not in sys.path:
    sys.path.insert(0, str(PARSER_DIR))


def real_pdf_dir() -> Path | None:
    """Каталог с реальными PDF (не входят в публичный репозиторий).

    Ищется в KTI_REAL_PDF_DIR или reference/_incoming. Если файлов нет,
    тесты на реальных PDF пропускаются (skip), а не выдаются за пройденные.
    """
    import os

    candidates = []
    env = os.environ.get("KTI_REAL_PDF_DIR")
    if env:
        candidates.append(Path(env))
    candidates.append(PROJECT_DIR / "reference" / "_incoming")
    for c in candidates:
        if (c / "schedule_live_2026-12-18.pdf").exists() and (
            c / "schedule_previous_2026-12-10.pdf"
        ).exists():
            return c
    return None


def make_entry(
    *,
    group: str = "Т-23",
    date: str = "2026-12-21",
    day_index: int = 1,
    day_name: str = "Понедельник",
    lesson: int = 1,
    start: str | None = "08:40",
    end: str | None = "10:05",
    time_original: str | None = "08:40-10:05",
    subject: str = "История",
    room: str = "",
    teacher: str = "Шапкина А.А.",
    subgroup: str = "",
    n: int = 1,
) -> dict:
    base = f"{group}|{date}|{lesson}|{subgroup}"
    return {
        "entryId": base if n == 1 else f"{base}#{n}",
        "groupName": group,
        "date": date,
        "dayIndex": day_index,
        "dayName": day_name,
        "lessonNumber": lesson,
        "startTime": start,
        "endTime": end,
        "timeOriginal": time_original or "",
        "subject": subject,
        "room": room,
        "teacher": teacher,
        "subgroup": subgroup,
    }


def make_week(
    week_start: str = "2026-12-21",
    week_end: str = "2026-12-26",
    entries: list[dict] | None = None,
    groups: list[str] | None = None,
    pdf_sha: str = "a" * 64,
    changed_at: str = "2026-12-20T10:00:00Z",
) -> dict:
    from kti_schedule.pdf_parser import entry_sort_key
    from kti_schedule.semantics import semantic_sha256

    if entries is None:
        entries = [make_entry()]
    entries = sorted([dict(e) for e in entries], key=entry_sort_key)
    if groups is None:
        seen = []
        for e in entries:
            if e["groupName"] not in seen:
                seen.append(e["groupName"])
        groups = seen or ["Т-23"]
    week = {
        "weekStart": week_start,
        "weekEnd": week_end,
        "pdfSha256": pdf_sha,
        "semanticSha256": "",
        "changedAt": changed_at,
        "groups": groups,
        "entries": entries,
    }
    week["semanticSha256"] = semantic_sha256(week)
    return week


def week_entries(dates: list[str]) -> list[dict]:
    """Простая валидная неделя: по одной паре в каждый из дней."""
    from datetime import date

    out = []
    for d in dates:
        di = date.fromisoformat(d).weekday() + 1
        out.append(
            make_entry(
                date=d,
                day_index=di,
                day_name=("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота")[di - 1],
                lesson=1,
                start="08:40",
                end="10:05",
                time_original="08:40-10:05",
            )
        )
    return out
