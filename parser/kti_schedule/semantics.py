"""Каноническое семантическое представление недели, SHA-256 и diff.

Алгоритм подсчёта изменений (документируется в README_RU.md и TEST_PLAN):
* записи сопоставляются по стабильному ключу entryId
  (группа + дата + номер пары + подгруппа, при дублях — с суффиксом #2, #3…);
* совпавший ключ с отличающимися семантическими полями — 1 изменение
  (не removal + addition);
* ключ только в новой неделе — 1 добавление; только в старой — 1 удаление;
* общее число изменённых занятий = changed + added + removed;
* изменение списка групп и границ недели считается отдельно и явно
  отражается в сообщении («Изменён список групп» / «Изменён диапазон дат»).
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

SEMANTIC_ENTRY_FIELDS = (
    "groupName",
    "date",
    "dayIndex",
    "dayName",
    "lessonNumber",
    "startTime",
    "endTime",
    "timeOriginal",
    "subject",
    "room",
    "teacher",
    "subgroup",
)


def normalize_text(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(str(value).replace(" ", " ").split()).strip()


def canonical_entry(e: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for f in SEMANTIC_ENTRY_FIELDS:
        v = e.get(f)
        if f in ("dayIndex", "lessonNumber"):
            out[f] = int(v)
        elif v is None:
            out[f] = None
        else:
            out[f] = normalize_text(v)
    return out


def canonical_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    canon = [canonical_entry(e) for e in entries]
    canon.sort(key=_entry_sort_key)
    return canon


def _entry_sort_key(e: dict[str, Any]) -> tuple:
    return (
        e["date"],
        e["lessonNumber"],
        e["groupName"],
        e["subgroup"] or "",
        e["subject"],
        e["room"] or "",
        e["teacher"] or "",
        e["startTime"] or "",
        e["endTime"] or "",
        e["dayIndex"],
        e["dayName"],
        e["timeOriginal"] or "",
    )


def canonical_semantic(week: dict[str, Any]) -> dict[str, Any]:
    return {
        "weekStart": week["weekStart"],
        "weekEnd": week["weekEnd"],
        "groups": sorted(normalize_text(g) for g in week.get("groups", [])),
        "entries": canonical_entries(week.get("entries", [])),
    }


def semantic_sha256(week: dict[str, Any]) -> str:
    payload = json.dumps(
        canonical_semantic(week), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _identity_map(entries: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Строит ключи entryId; если entryId нет — вычисляет по правилам контракта."""
    counts: dict[str, int] = {}
    out: dict[str, dict[str, Any]] = {}
    for e in entries:
        base = e.get("entryId") or (
            f"{normalize_text(e['groupName'])}|{e['date']}|{int(e['lessonNumber'])}|"
            f"{normalize_text(e.get('subgroup'))}"
        )
        n = counts.get(base, 0)
        counts[base] = n + 1
        key = base if n == 0 else f"{base}#{n + 1}"
        out[key] = canonical_entry(e)
    return out


def diff_weeks(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """Сравнение двух недель. Возвращает счётчики и списки ключей."""
    old_map = _identity_map(old.get("entries", []))
    new_map = _identity_map(new.get("entries", []))
    added = sorted(k for k in new_map if k not in old_map)
    removed = sorted(k for k in old_map if k not in new_map)
    changed = sorted(
        k for k in new_map if k in old_map and new_map[k] != old_map[k]
    )
    old_groups = sorted(normalize_text(g) for g in old.get("groups", []))
    new_groups = sorted(normalize_text(g) for g in new.get("groups", []))
    range_changed = (old.get("weekStart"), old.get("weekEnd")) != (
        new.get("weekStart"),
        new.get("weekEnd"),
    )
    groups_changed = old_groups != new_groups
    total = len(added) + len(removed) + len(changed)
    return {
        "added": len(added),
        "removed": len(removed),
        "changed": len(changed),
        "total": total,
        "addedKeys": added,
        "removedKeys": removed,
        "changedKeys": changed,
        "groupsChanged": groups_changed,
        "addedGroups": [g for g in new_groups if g not in old_groups],
        "removedGroups": [g for g in old_groups if g not in new_groups],
        "rangeChanged": range_changed,
        "identical": total == 0 and not groups_changed and not range_changed,
    }
