"""Состояние конвейера: ACTIVE / NEXT, promotion, обработка кандидата.

Правила (ТЗ §6):
* сохранённые валидные данные — основной источник показа;
* кандидат сначала полностью проверяется, затем атомарно заменяет состояние;
* одинаковые даты — изменения применяются сразу в ACTIVE или NEXT;
* новая неделя после текущей сохраняется в NEXT до окончания последних занятий
  ACTIVE (по всем группам), затем атомарно повышается;
* более старый PDF не откатывает сохранённое;
* ошибка загрузки/разбора/проверки не обнуляет сохранённые данные;
* неизвестное время окончания — консервативно: конец учебного дня 23:59:59 MSK;
* перекрывающиеся диапазоны отклоняются с диагностикой;
* lastSourceCheckAt обновляется при каждой проверке, changedAt — только при
  изменении содержимого; успешная проверка без изменений обновляет
  lastSuccessfulSourceCheckAt, но не changedAt.
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .pdf_parser import PARSER_VERSION
from .semantics import diff_weeks
from .validation import ValidationError, validate_week

SCHEMA_VERSION = 1
TIMEZONE_NAME = "Europe/Moscow"
MSK = ZoneInfo(TIMEZONE_NAME)
DEFAULT_SOURCE_URL = "https://kalachteh.ru/schedule/schedule.pdf"

STATUS_ACTIVE_CREATED = "ACTIVE_CREATED"
STATUS_ACTIVE_REPLACED = "ACTIVE_REPLACED"
STATUS_ACTIVE_UNCHANGED = "ACTIVE_UNCHANGED"
STATUS_NEXT_SAVED = "NEXT_SAVED"
STATUS_NEXT_REPLACED = "NEXT_REPLACED"
STATUS_NEXT_UNCHANGED = "NEXT_UNCHANGED"
STATUS_STALE_IGNORED = "STALE_IGNORED"
STATUS_PROMOTED = "PROMOTED"
STATUS_SOURCE_ERROR = "SOURCE_ERROR"
STATUS_REJECTED = "REJECTED"
STATUS_NO_DATA = "NO_DATA"


# --- время -----------------------------------------------------------------

def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc).replace(microsecond=0)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso_utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def msk_now(dt: datetime) -> datetime:
    return dt.astimezone(MSK)


def msk_today(dt: datetime) -> date:
    return msk_now(dt).date()


def format_date_ru(iso_date: str) -> str:
    d = date.fromisoformat(iso_date)
    return d.strftime("%d.%m.%Y")


def format_range(week: dict[str, Any] | str, week_end: str | None = None) -> str:
    if isinstance(week, dict):
        start, end = week["weekStart"], week["weekEnd"]
    else:
        start, end = week, week_end or week
    return f"{format_date_ru(start)}–{format_date_ru(end)}"


def _parse_hhmm(value: str) -> time:
    hh, mm = value.split(":")
    return time(int(hh), int(mm))


def entry_conservative_end_msk(entry: dict[str, Any]) -> datetime:
    """Конец занятия по Москве; при неизвестном времени — конец учебного дня."""
    day = date.fromisoformat(entry["date"])
    if entry.get("endTime"):
        return datetime.combine(day, _parse_hhmm(entry["endTime"]), MSK)
    return datetime.combine(day, time(23, 59, 59), MSK)


def entry_start_msk(entry: dict[str, Any]) -> datetime | None:
    if not entry.get("startTime"):
        return None
    day = date.fromisoformat(entry["date"])
    return datetime.combine(day, _parse_hhmm(entry["startTime"]), MSK)


def week_finished_at(week: dict[str, Any]) -> datetime:
    """Момент, после которого все занятия недели (по всем группам) окончены."""
    ends = [entry_conservative_end_msk(e) for e in week.get("entries", [])]
    if not ends:
        day = date.fromisoformat(week["weekEnd"])
        return datetime.combine(day, time(23, 59, 59), MSK)
    return max(ends)


def week_finished(week: dict[str, Any], now: datetime) -> bool:
    return msk_now(now) >= week_finished_at(week)


def ranges_overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    a_start, a_end = date.fromisoformat(a["weekStart"]), date.fromisoformat(a["weekEnd"])
    b_start, b_end = date.fromisoformat(b["weekStart"]), date.fromisoformat(b["weekEnd"])
    return a_start <= b_end and b_start <= a_end


# --- состояние -------------------------------------------------------------

def empty_state(source_url: str = DEFAULT_SOURCE_URL) -> dict[str, Any]:
    return {
        "schemaVersion": SCHEMA_VERSION,
        "parserVersion": PARSER_VERSION,
        "sourceUrl": source_url,
        "timezone": TIMEZONE_NAME,
        "active": None,
        "next": None,
        "previousActive": None,
        "generatedAt": None,
        "lastSourceCheckAt": None,
        "lastSuccessfulSourceCheckAt": None,
        "lastSourceError": None,
        "status": STATUS_NO_DATA,
        "sourceStatus": "ERROR",
        "message": "Расписание ещё не загружено.",
        "diagnostics": [],
    }


def normalize_state(raw: dict[str, Any] | None, source_url: str = DEFAULT_SOURCE_URL) -> dict[str, Any]:
    state = empty_state(source_url)
    if not isinstance(raw, dict):
        return state
    for key in state:
        if key in raw:
            state[key] = raw[key]
    if not state.get("sourceUrl"):
        state["sourceUrl"] = source_url
    return state


def load_state(path: str | os.PathLike[str], source_url: str = DEFAULT_SOURCE_URL) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        return empty_state(source_url)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        # повреждённый файл состояния не должен ронять конвейер насовсем
        state = empty_state(source_url)
        state["diagnostics"] = ["Файл состояния повреждён; начато с пустого состояния."]
        return state
    return normalize_state(raw, source_url)


def save_json_atomic(path: str | os.PathLike[str], obj: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=p.name + ".", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, p)
        try:
            dir_fd = os.open(str(p.parent), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def save_state(path: str | os.PathLike[str], state: dict[str, Any]) -> None:
    save_json_atomic(path, state)


def publish_document(state: dict[str, Any]) -> dict[str, Any]:
    """Опубликованный JSON: ровно поля контракта, без служебной истории."""
    return {
        "schemaVersion": SCHEMA_VERSION,
        "parserVersion": state.get("parserVersion", PARSER_VERSION),
        "sourceUrl": state.get("sourceUrl", DEFAULT_SOURCE_URL),
        "timezone": TIMEZONE_NAME,
        "generatedAt": state.get("generatedAt"),
        "lastSourceCheckAt": state.get("lastSourceCheckAt"),
        "lastSuccessfulSourceCheckAt": state.get("lastSuccessfulSourceCheckAt"),
        "status": state.get("status", STATUS_NO_DATA),
        "sourceStatus": state.get("sourceStatus", "ERROR"),
        "message": state.get("message", ""),
        "diagnostics": list(state.get("diagnostics", [])),
        "active": copy.deepcopy(state.get("active")),
        "next": copy.deepcopy(state.get("next")),
    }


# --- сообщения -------------------------------------------------------------

def _join_list(items: list[str]) -> str:
    return ", ".join(items)


def _group_suffix(diff: dict[str, Any]) -> str:
    parts: list[str] = []
    if diff.get("groupsChanged"):
        bits: list[str] = []
        if diff.get("addedGroups"):
            bits.append("добавлены: " + _join_list(diff["addedGroups"]))
        if diff.get("removedGroups"):
            bits.append("удалены: " + _join_list(diff["removedGroups"]))
        parts.append("Изменён список групп" + (": " + "; ".join(bits) if bits else "") + ".")
    if diff.get("rangeChanged"):
        parts.append("Изменён диапазон дат.")
    return (" " + " ".join(parts)) if parts else ""


def _updated_message(prefix: str, week: dict[str, Any], diff: dict[str, Any]) -> str:
    msg = f"{prefix} на {format_range(week)} обновлено. Изменено занятий: {diff['total']}."
    return msg + _group_suffix(diff)


# --- основной переход ------------------------------------------------------

def _valid_candidate(week: dict[str, Any]) -> list[str]:
    return validate_week(week)


def ingest_candidate(
    state: dict[str, Any],
    candidate: dict[str, Any] | None,
    *,
    now: datetime | None = None,
    source_ok: bool = True,
    error: str | None = None,
    diagnostics: list[str] | None = None,
) -> dict[str, Any]:
    """Возвращает НОВОЕ состояние после проверки источника и кандидата.

    candidate — неделя по контракту (без финального changedAt либо с ним;
    при изменении changedAt выставляется в now).
    """
    now = now or utc_now()
    now_iso = iso_utc(now)
    prev = copy.deepcopy(state)
    nxt_state = copy.deepcopy(state)
    nxt_state["generatedAt"] = now_iso
    nxt_state["lastSourceCheckAt"] = now_iso
    nxt_state["lastSourceError"] = None
    run_diags: list[str] = list(diagnostics or [])

    def finish(status: str, message: str, *, source_status: str, ok_check: bool) -> dict[str, Any]:
        nxt_state["status"] = status
        nxt_state["message"] = message
        nxt_state["sourceStatus"] = source_status
        nxt_state["diagnostics"] = run_diags[:30]
        if ok_check:
            nxt_state["lastSuccessfulSourceCheckAt"] = now_iso
        else:
            nxt_state["lastSourceError"] = message if error is None else error
        return nxt_state

    # 1. Продвижение NEXT → ACTIVE по времени (работает и при ошибке источника).
    promoted = False
    if nxt_state.get("active") and nxt_state.get("next"):
        try:
            if week_finished(nxt_state["active"], now):
                nxt_state["previousActive"] = nxt_state["active"]
                nxt_state["active"] = nxt_state["next"]
                nxt_state["next"] = None
                promoted = True
                run_diags.append(
                    "Следующая неделя стала текущей: " + format_range(nxt_state["active"])
                )
        except Exception as exc:  # повреждённые сохранённые данные
            run_diags.append(f"Не удалось проверить окончание активной недели: {exc}")

    if not source_ok or candidate is None:
        reason = error or "источник недоступен"
        nxt_state["diagnostics"] = run_diags[:30] + [reason][: 30 - len(run_diags[:30])]
        nxt_state["lastSourceError"] = reason
        base_msg = "Не удалось проверить расписание на сайте. Сохранённые данные не изменены."
        if promoted:
            base_msg = "Наступила следующая учебная неделя. " + base_msg
        nxt_state["status"] = STATUS_SOURCE_ERROR
        nxt_state["message"] = base_msg
        nxt_state["sourceStatus"] = "ERROR"
        return nxt_state

    # 2. Полная проверка кандидата до любых изменений данных.
    errors = _valid_candidate(candidate)
    if errors:
        nxt_state["status"] = STATUS_SOURCE_ERROR
        nxt_state["message"] = "Получено некорректное расписание. Сохранённые данные не изменены."
        nxt_state["sourceStatus"] = "ERROR"
        nxt_state["diagnostics"] = ([*run_diags, *errors])[:30]
        nxt_state["lastSourceError"] = "; ".join(errors)[:500]
        return nxt_state

    cand = copy.deepcopy(candidate)

    def reject_ambiguous(detail: str) -> dict[str, Any]:
        nxt_state["status"] = STATUS_REJECTED
        nxt_state["message"] = (
            "Расписание не применено: неоднозначный диапазон дат. "
            "Сохранённые данные не изменены."
        )
        nxt_state["sourceStatus"] = "ERROR"
        nxt_state["diagnostics"] = ([*run_diags, detail])[:30]
        nxt_state["lastSourceError"] = detail[:500]
        return nxt_state

    active = nxt_state.get("active")
    next_week = nxt_state.get("next")
    final_status = STATUS_ACTIVE_UNCHANGED
    final_message = ""

    # 3. Нет активного расписания — сохраняем валидный диапазон как ACTIVE.
    if active is None:
        cand["changedAt"] = now_iso
        nxt_state["active"] = cand
        nxt_state["next"] = None
        final_status = STATUS_ACTIVE_CREATED
        future = date.fromisoformat(cand["weekStart"]) > msk_today(now)
        if future:
            final_message = (
                f"Сохранено расписание на будущую неделю {format_range(cand)}. "
                f"Групп: {len(cand['groups'])}, занятий: {len(cand['entries'])}."
            )
        else:
            final_message = (
                f"Сохранено расписание на {format_range(cand)}. "
                f"Групп: {len(cand['groups'])}, занятий: {len(cand['entries'])}."
            )
        if week_finished(cand, now):
            final_message += " Неделя в документе уже завершилась."
        return _finish_ok(
            nxt_state, run_diags, now_iso, final_status, final_message, promoted
        )

    # 4. Сравнение с активной неделей / слотом NEXT.
    try:
        active_finished = week_finished(active, now)
    except Exception:
        active_finished = False

    if cand["weekStart"] == active["weekStart"]:
        if cand["weekEnd"] != active["weekEnd"]:
            return reject_ambiguous(
                f"Диапазон {format_range(cand)} пересекается с активным "
                f"{format_range(active)} при разных датах окончания."
            )
        # Возможны перекрытия с NEXT? NEXT всегда позже active.
        if next_week and ranges_overlap(cand, next_week):
            return reject_ambiguous(
                f"Диапазон {format_range(cand)} пересекается с сохранённой следующей неделей."
            )
        if cand["pdfSha256"] == active.get("pdfSha256"):
            final_status = STATUS_ACTIVE_UNCHANGED
            final_message = "Расписание без изменений."
        else:
            diff = diff_weeks(active, cand)
            if diff["identical"]:
                active["pdfSha256"] = cand["pdfSha256"]
                nxt_state["active"] = active
                final_status = STATUS_ACTIVE_UNCHANGED
                final_message = "Расписание без изменений."
            else:
                cand["changedAt"] = now_iso
                nxt_state["previousActive"] = active
                nxt_state["active"] = cand
                final_status = STATUS_ACTIVE_REPLACED
                final_message = _updated_message("Текущее расписание", cand, diff)
        return _finish_ok(nxt_state, run_diags, now_iso, final_status, final_message, promoted)

    if cand["weekStart"] < active["weekStart"]:
        if ranges_overlap(cand, active):
            return reject_ambiguous(
                f"Диапазон {format_range(cand)} частично перекрывает активный "
                f"{format_range(active)}."
            )
        if next_week and ranges_overlap(cand, next_week):
            return reject_ambiguous(
                f"Диапазон {format_range(cand)} частично перекрывает следующую неделю."
            )
        final_status = STATUS_STALE_IGNORED
        final_message = "На сайте найдено более старое расписание. Сохранённые данные не изменены."
        return _finish_ok(nxt_state, run_diags, now_iso, final_status, final_message, promoted)

    # cand.weekStart > active.weekStart
    if ranges_overlap(cand, active):
        return reject_ambiguous(
            f"Диапазон {format_range(cand)} частично перекрывает активный "
            f"{format_range(active)}."
        )

    if active_finished:
        # Активных незавершённых занятий нет, следующей недели нет —
        # новый диапазон применяется сразу как ACTIVE.
        if next_week is not None:
            # после promotion next обычно None; если остался — решаем по датам
            if cand["weekStart"] == next_week["weekStart"]:
                active = next_week
                nxt_state["active"] = next_week
                nxt_state["next"] = None
            elif cand["weekStart"] < next_week["weekStart"]:
                return _finish_ok(
                    nxt_state, run_diags, now_iso, STATUS_STALE_IGNORED,
                    "На сайте найдено более старое расписание. Сохранённые данные не изменены.",
                    promoted,
                )
            else:
                nxt_state["next"] = None
        diff = diff_weeks(active, cand)
        cand["changedAt"] = now_iso
        nxt_state["previousActive"] = active
        nxt_state["active"] = cand
        if cand["weekStart"] != _next_expected_start(active):
            run_diags.append(
                f"Пропущен диапазон между {format_range(active)} и {format_range(cand)}."
            )
        final_status = STATUS_ACTIVE_REPLACED
        final_message = _updated_message("Текущее расписание", cand, diff)
        return _finish_ok(nxt_state, run_diags, now_iso, final_status, final_message, promoted)

    # Активная неделя ещё идёт — работаем со слотом NEXT.
    if next_week is None:
        cand["changedAt"] = now_iso
        nxt_state["next"] = cand
        final_status = STATUS_NEXT_SAVED
        final_message = (
            f"Сохранено расписание на следующую неделю: {format_range(cand)}. "
            "Текущее расписание будет показываться до окончания последних занятий. "
            f"Групп: {len(cand['groups'])}, занятий: {len(cand['entries'])}."
        )
        if cand["weekStart"] != _next_expected_start(active):
            run_diags.append(
                f"Следующая неделя идёт не сразу за активной: {format_range(active)} → "
                f"{format_range(cand)}."
            )
        return _finish_ok(nxt_state, run_diags, now_iso, final_status, final_message, promoted)

    if cand["weekStart"] == next_week["weekStart"]:
        if cand["weekEnd"] != next_week["weekEnd"]:
            return reject_ambiguous(
                f"Диапазон {format_range(cand)} не совпадает с сохранённой следующей неделей."
            )
        if cand["pdfSha256"] == next_week.get("pdfSha256"):
            final_status = STATUS_NEXT_UNCHANGED
            final_message = "Следующая неделя уже сохранена. Расписание без изменений."
        else:
            diff = diff_weeks(next_week, cand)
            if diff["identical"]:
                next_week["pdfSha256"] = cand["pdfSha256"]
                nxt_state["next"] = next_week
                final_status = STATUS_NEXT_UNCHANGED
                final_message = "Следующая неделя уже сохранена. Расписание без изменений."
            else:
                cand["changedAt"] = now_iso
                nxt_state["next"] = cand
                final_status = STATUS_NEXT_REPLACED
                final_message = (
                    f"Расписание на следующую неделю {format_range(cand)} обновлено. "
                    f"Изменено занятий: {diff['total']}." + _group_suffix(diff)
                )
        return _finish_ok(nxt_state, run_diags, now_iso, final_status, final_message, promoted)

    if cand["weekStart"] < next_week["weekStart"]:
        if ranges_overlap(cand, next_week):
            return reject_ambiguous(
                f"Диапазон {format_range(cand)} частично перекрывает сохранённую "
                f"следующую неделю {format_range(next_week)}."
            )
        final_status = STATUS_STALE_IGNORED
        final_message = "На сайте найдено более старое расписание. Сохранённые данные не изменены."
        return _finish_ok(nxt_state, run_diags, now_iso, final_status, final_message, promoted)

    # Кандидат новее сохранённой NEXT — заменяем слот (не теряем более свежее).
    if ranges_overlap(cand, next_week):
        return reject_ambiguous(
            f"Диапазон {format_range(cand)} частично перекрывает сохранённую "
            f"следующую неделю {format_range(next_week)}."
        )
    diff = diff_weeks(next_week, cand)
    if cand["weekStart"] != _next_expected_start(next_week):
        run_diags.append(
            f"Пропущена неделя между сохранённой {format_range(next_week)} и новой "
            f"{format_range(cand)}."
        )
    cand["changedAt"] = now_iso
    nxt_state["next"] = cand
    final_status = STATUS_NEXT_REPLACED
    final_message = (
        f"Сохранено расписание на следующую неделю: {format_range(cand)}. "
        "Текущее расписание будет показываться до окончания последних занятий. "
        f"Изменено занятий по сравнению с прежней следующей неделей: {diff['total']}."
        + _group_suffix(diff)
    )
    return _finish_ok(nxt_state, run_diags, now_iso, final_status, final_message, promoted)


def _next_expected_start(week: dict[str, Any]) -> str:
    return (date.fromisoformat(week["weekStart"]) + timedelta(days=7)).isoformat()


def _finish_ok(
    state: dict[str, Any],
    run_diags: list[str],
    now_iso: str,
    status: str,
    message: str,
    promoted: bool,
) -> dict[str, Any]:
    if promoted:
        message = "Наступила следующая учебная неделя. " + message
    state["status"] = status
    state["message"] = message
    state["sourceStatus"] = "OK"
    state["lastSuccessfulSourceCheckAt"] = now_iso
    state["lastSourceError"] = None
    state["diagnostics"] = run_diags[:30]
    return state


def ingest_source_error(
    state: dict[str, Any],
    error: str,
    *,
    now: datetime | None = None,
    diagnostics: list[str] | None = None,
) -> dict[str, Any]:
    return ingest_candidate(
        state, None, now=now, source_ok=False, error=error, diagnostics=diagnostics
    )


def record_no_data_check(state: dict[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
    """Успешная проверка, но валидного расписания ещё нет (например, первый запуск)."""
    now = now or utc_now()
    nxt_state = copy.deepcopy(state)
    now_iso = iso_utc(now)
    nxt_state["generatedAt"] = now_iso
    nxt_state["lastSourceCheckAt"] = now_iso
    nxt_state["status"] = STATUS_NO_DATA
    nxt_state["sourceStatus"] = "ERROR"
    nxt_state["message"] = "Расписание ещё не загружено."
    return nxt_state


def is_valid_active_week(week: Any) -> bool:
    return isinstance(week, dict) and not validate_week(week, "active")


__all__ = [
    "MSK",
    "SCHEMA_VERSION",
    "STATUS_ACTIVE_CREATED",
    "STATUS_ACTIVE_REPLACED",
    "STATUS_ACTIVE_UNCHANGED",
    "STATUS_NEXT_SAVED",
    "STATUS_NEXT_REPLACED",
    "STATUS_NEXT_UNCHANGED",
    "STATUS_STALE_IGNORED",
    "STATUS_PROMOTED",
    "STATUS_SOURCE_ERROR",
    "STATUS_REJECTED",
    "STATUS_NO_DATA",
    "ValidationError",
    "empty_state",
    "entry_conservative_end_msk",
    "entry_start_msk",
    "format_range",
    "ingest_candidate",
    "ingest_source_error",
    "iso_utc",
    "load_state",
    "msk_now",
    "msk_today",
    "normalize_state",
    "parse_iso_utc",
    "publish_document",
    "record_no_data_check",
    "save_json_atomic",
    "save_state",
    "utc_now",
    "week_finished",
    "week_finished_at",
]
