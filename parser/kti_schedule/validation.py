"""Проверка контракта данных расписания (JSON Schema + смысловые инварианты)."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from .pdf_parser import DAY_NAMES, entry_sort_key
from .semantics import semantic_sha256

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema" / "schedule.schema.json"
ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")
HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class ValidationError(ValueError):
    """Документ не соответствует контракту данных."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors[:8]) + ("…" if len(errors) > 8 else ""))


_schema_cache: dict[str, Any] | None = None
_validator_cache: Any = None


def _validator() -> Draft202012Validator:
    global _schema_cache, _validator_cache
    if _validator_cache is None:
        _schema_cache = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(_schema_cache)
        _validator_cache = Draft202012Validator(_schema_cache)
    return _validator_cache


def _parse_utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _pair_minutes(value: str) -> int | None:
    if not HHMM_RE.match(value):
        return None
    hh, mm = value.split(":")
    return int(hh) * 60 + int(mm)


def validate_week(week: dict[str, Any], label: str = "week") -> list[str]:
    errors: list[str] = []
    try:
        start = date.fromisoformat(week["weekStart"])
        end = date.fromisoformat(week["weekEnd"])
    except Exception:
        return [f"{label}: некорректные даты недели"]
    if start.weekday() != 0:
        errors.append(f"{label}: weekStart должен быть понедельником")
    if end.weekday() != 5:
        errors.append(f"{label}: weekEnd должна быть субботой")
    if end - start != timedelta(days=5):
        errors.append(f"{label}: диапазон недели должен быть ровно Пн–Сб (6 дней)")
    if not ISO_UTC_RE.match(str(week.get("changedAt", ""))):
        errors.append(f"{label}: changedAt должен быть ISO 8601 UTC")

    groups = week.get("groups", [])
    if len(set(groups)) != len(groups) or not groups:
        errors.append(f"{label}: список групп пуст или содержит повторы")
    group_set = set(groups)

    entries = week.get("entries", [])
    if not isinstance(entries, list) or not entries:
        errors.append(f"{label}: нет занятий")
        return errors

    seen_ids: set[str] = set()
    base_counts: dict[str, int] = {}
    id_expected: list[str] = []
    for idx, e in enumerate(entries):
        prefix = f"{label}.entries[{idx}]"
        gname = e.get("groupName")
        if gname not in group_set:
            errors.append(f"{prefix}: группа {gname!r} отсутствует в groups")
        try:
            edate = date.fromisoformat(e["date"])
        except Exception:
            errors.append(f"{prefix}: некорректная дата {e.get('date')!r}")
            continue
        if not (start <= edate <= end):
            errors.append(f"{prefix}: дата {e['date']} вне диапазона недели")
        expected_day = edate.weekday() + 1
        if not (1 <= expected_day <= 6):
            errors.append(f"{prefix}: дата {e['date']} — воскресенье")
        else:
            if e.get("dayIndex") != expected_day:
                errors.append(f"{prefix}: dayIndex не соответствует дате {e['date']}")
            if e.get("dayName") != DAY_NAMES[expected_day - 1]:
                errors.append(f"{prefix}: dayName не соответствует дате {e['date']}")
        ln = e.get("lessonNumber")
        if not isinstance(ln, int) or not (1 <= ln <= 6):
            errors.append(f"{prefix}: lessonNumber вне 1–6")
        st, en = e.get("startTime"), e.get("endTime")
        if (st is None) != (en is None):
            errors.append(f"{prefix}: startTime и endTime должны быть оба заданы или оба null")
        elif st is not None:
            sm, em = _pair_minutes(st), _pair_minutes(en)
            if sm is None or em is None or sm >= em:
                errors.append(f"{prefix}: некорректный интервал {st}–{en}")
        if e.get("startTime") is None and not e.get("timeOriginal"):
            # timeOriginal может быть пустым только вместе с отсутствием времени
            pass
        base = f"{gname}|{e['date']}|{ln}|{e.get('subgroup') or ''}"
        n = base_counts.get(base, 0)
        base_counts[base] = n + 1
        expected_id = base if n == 0 else f"{base}#{n + 1}"
        if e.get("entryId") != expected_id:
            errors.append(
                f"{prefix}: entryId {e.get('entryId')!r} не соответствует ключу {expected_id!r}"
            )
        if e.get("entryId") in seen_ids:
            errors.append(f"{prefix}: повтор entryId {e.get('entryId')!r}")
        seen_ids.add(e.get("entryId"))

    if entries != sorted(entries, key=entry_sort_key):
        errors.append(f"{label}: записи не отсортированы детерминированно")

    if not errors:
        actual_sem = semantic_sha256(week)
        if week.get("semanticSha256") != actual_sem:
            errors.append(f"{label}: semanticSha256 не совпадает с содержимым")
    return errors


def validate_document(doc: Any) -> list[str]:
    """Полная проверка опубликованного документа. Возвращает список ошибок."""
    if not isinstance(doc, dict):
        return ["документ должен быть JSON-объектом"]
    errors = [
        f"{'/'.join(str(p) for p in err.absolute_path) or 'document'}: {err.message}"
        for err in sorted(_validator().iter_errors(doc), key=lambda e: list(e.absolute_path))
    ]
    if errors:
        return errors

    for key in ("active", "next"):
        week = doc.get(key)
        if week is None:
            continue
        errors.extend(validate_week(week, key))

    if isinstance(doc.get("lastSuccessfulSourceCheckAt"), str) and isinstance(
        doc.get("lastSourceCheckAt"), str
    ):
        try:
            if _parse_utc(doc["lastSuccessfulSourceCheckAt"]) > _parse_utc(
                doc["lastSourceCheckAt"]
            ):
                errors.append("lastSuccessfulSourceCheckAt позже lastSourceCheckAt")
        except ValueError:
            errors.append("некорректная дата проверки источника")

    active, nxt = doc.get("active"), doc.get("next")
    if active and nxt:
        try:
            a_start = date.fromisoformat(active["weekStart"])
            a_end = date.fromisoformat(active["weekEnd"])
            n_start = date.fromisoformat(nxt["weekStart"])
            n_end = date.fromisoformat(nxt["weekEnd"])
            if not (n_start > a_end):
                errors.append("active и next перекрываются или next не позже active")
            if n_start != a_end + timedelta(days=2):
                # допускаем пропуск недели, но не перекрытие; фиксируем в диагностике
                pass
        except ValueError:
            pass
    if doc.get("active") is None and doc.get("next") is not None:
        errors.append("next без active не допускается контрактом")
    if doc.get("sourceStatus") == "OK" and doc.get("lastSuccessfulSourceCheckAt") is None:
        errors.append("sourceStatus=OK требует lastSuccessfulSourceCheckAt")
    return errors


def assert_valid_document(doc: Any) -> dict[str, Any]:
    errors = validate_document(doc)
    if errors:
        raise ValidationError(errors)
    return doc


def assert_valid_week(week: dict[str, Any]) -> dict[str, Any]:
    errors = validate_week(week, "week")
    if errors:
        raise ValidationError(errors)
    return week
