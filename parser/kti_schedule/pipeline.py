"""CLI конвейера: загрузка PDF → разбор → проверка → состояние → публикация JSON.

Пример:
    python -P -m kti_schedule.pipeline --state .state/state.json --out public/schedule.json

Каждые 30 секунд (настраивается --progress-interval) выводится отдельная
строка прогресса для NVDA: этап, прошедшее время, байты/всего, скорость.
Без перерисовки терминала и без «тихого зависания».
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import fetch as fetch_mod
from .pdf_parser import LayoutError, PARSER_VERSION, parse_pdf_bytes, result_to_week_dict
from .state import (
    DEFAULT_SOURCE_URL,
    SCHEMA_VERSION,
    STATUS_NO_DATA,
    empty_state,
    ingest_candidate,
    ingest_source_error,
    iso_utc,
    load_state,
    publish_document,
    save_json_atomic,
    save_state,
    utc_now,
)
from .validation import ValidationError, assert_valid_document


class ProgressReporter:
    """Потокобезопасные строки прогресса без перерисовки терминала."""

    def __init__(self, interval: float = 30.0, stream=None):
        self.interval = max(1.0, float(interval))
        self.stream = stream or sys.stdout
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.started = time.monotonic()
        self.stage_started = self.started
        self.stage = "запуск"
        self.downloaded = 0
        self.total: int | None = None
        self.extra = ""

    def _fmt_elapsed(self, seconds: float) -> str:
        seconds = int(seconds)
        h, rem = divmod(seconds, 3600)
        m, s = divmod(rem, 60)
        return f"{h:02d}:{m:02d}:{s:02d}"

    def _fmt_bytes(self, value: int) -> str:
        return f"{value} байт" if value < 1024 else f"{value / 1024:.1f} КБ"

    def _line(self) -> str:
        elapsed = self._fmt_elapsed(time.monotonic() - self.started)
        parts = [f"[КТИ] {elapsed} | этап: {self.stage}"]
        if self.downloaded or self.total:
            total = self.total
            if total:
                pct = int(min(100, self.downloaded * 100 / total))
                parts.append(
                    f"{self.downloaded}/{total} байт ({pct}%), "
                    f"{self._fmt_bytes(self.downloaded)} из {self._fmt_bytes(total)}"
                )
            else:
                parts.append(f"{self.downloaded} байт загружено")
            stage_elapsed = time.monotonic() - self.stage_started
            if stage_elapsed >= 1.0 and self.downloaded > 0:
                speed = self.downloaded / stage_elapsed
                parts.append(f"{self._fmt_bytes(int(speed))}/с")
        if self.extra:
            parts.append(self.extra)
        return " | ".join(parts)

    def emit(self, text: str | None = None) -> None:
        with self._lock:
            line = text if text is not None else self._line()
            print(line, file=self.stream, flush=True)

    def set_stage(self, stage: str, *, downloaded: int = 0, total: int | None = None) -> None:
        with self._lock:
            self.stage = stage
            self.stage_started = time.monotonic()
            self.downloaded = downloaded
            self.total = total
            self.extra = ""
        self.emit()

    def set_download(self, downloaded: int, total: int | None) -> None:
        with self._lock:
            self.downloaded = downloaded
            self.total = total

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            self.emit()

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="kti-progress", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None


def _parse_now(value: str | None) -> datetime:
    if not value:
        return utc_now()
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def run_pipeline(
    *,
    state_path: Path,
    out_path: Path,
    pdf_path: Path | None = None,
    urls: tuple[str, ...] = fetch_mod.DEFAULT_URLS,
    source_url: str = DEFAULT_SOURCE_URL,
    now: datetime | None = None,
    progress: ProgressReporter | None = None,
    parser_version: str = PARSER_VERSION,
) -> tuple[dict[str, Any], dict[str, Any], int]:
    """Выполняет один цикл. Возвращает (state, published_doc, exit_code)."""
    now = now or utc_now()
    now_iso = iso_utc(now)
    reporter = progress or ProgressReporter()

    reporter.set_stage("загрузка состояния")
    state = load_state(state_path, source_url=source_url)
    if not isinstance(state, dict):
        state = empty_state(source_url)

    pdf_bytes: bytes | None = None
    diagnostics: list[str] = []
    error_text: str | None = None
    parse_diags: list[str] = []

    if pdf_path is not None:
        reporter.set_stage(f"чтение локального PDF: {pdf_path}")
        try:
            data = Path(pdf_path).read_bytes()
            if len(data) > fetch_mod.MAX_PDF_BYTES:
                raise ValueError("файл больше 20 МиБ")
            if not data:
                raise ValueError("файл пуст")
            pdf_bytes = data
            reporter.emit(
                f"[КТИ] прочитан локальный PDF: {len(data)} байт"
            )
        except Exception as exc:
            error_text = f"не удалось прочитать локальный PDF: {exc}"
    else:
        reporter.set_stage("загрузка PDF с сайта")

        def on_progress(stage: str, downloaded: int, total: int | None) -> None:
            if stage.startswith("download"):
                reporter.set_download(downloaded, total)

        result = fetch_mod.fetch_pdf(urls, progress=on_progress)
        diagnostics.extend(result.attempts)
        if result.ok and result.pdf_bytes is not None:
            pdf_bytes = result.pdf_bytes
            if result.url and result.url != source_url:
                diagnostics.append(f"PDF получен с резервного адреса: {result.url}")
            reporter.emit(
                f"[КТИ] PDF загружен: {len(pdf_bytes)} байт, способ: {result.method}, "
                f"адрес: {result.url}"
            )
        else:
            error_text = result.error or "не удалось загрузить PDF"

    new_state: dict[str, Any]
    if pdf_bytes is None:
        reporter.set_stage("обработка ошибки источника")
        new_state = ingest_source_error(
            state, error_text or "источник недоступен", now=now, diagnostics=diagnostics
        )
    else:
        reporter.set_stage("разбор PDF")
        try:
            parsed = parse_pdf_bytes(pdf_bytes)
            parse_diags = list(parsed.diagnostics)
            reporter.emit(
                f"[КТИ] PDF разобран: неделя {parsed.weekStart}–{parsed.weekEnd}, "
                f"групп: {len(parsed.groups)}, занятий: {len(parsed.entries)}, "
                f"диагностик: {len(parsed.diagnostics)}"
            )
            candidate = result_to_week_dict(parsed, changed_at=now_iso)
            reporter.set_stage("проверка данных и обновление состояния")
            new_state = ingest_candidate(
                state,
                candidate,
                now=now,
                diagnostics=[*diagnostics, *parse_diags],
            )
            if new_state.get("status") in ("ACTIVE_CREATED", "NEXT_SAVED") and new_state.get("diagnostics"):
                pass
        except LayoutError as exc:
            new_state = ingest_source_error(
                state,
                f"структура PDF не поддерживается: {exc}",
                now=now,
                diagnostics=diagnostics,
            )
        except Exception as exc:  # ошибка разбора/проверки не должна терять данные
            new_state = ingest_source_error(
                state,
                f"ошибка обработки PDF: {type(exc).__name__}: {exc}",
                now=now,
                diagnostics=diagnostics,
            )

    new_state["parserVersion"] = parser_version
    new_state["timezone"] = "Europe/Moscow"
    new_state["schemaVersion"] = SCHEMA_VERSION
    new_state["sourceUrl"] = source_url

    doc = publish_document(new_state)
    try:
        assert_valid_document(doc)
    except ValidationError as exc:
        # Крайняя защита: не публикуем невалидный документ; состояние сохраняем
        # только если оно само валидно, иначе откатываемся к прежнему.
        print(f"[КТИ] ОШИБКА: опубликованный документ не прошёл проверку: {exc}", file=sys.stderr, flush=True)
        fallback_state = state if state.get("active") or state.get("next") else new_state
        doc = publish_document(fallback_state)
        try:
            assert_valid_document(doc)
        except ValidationError:
            # последний шанс — пустой NO_DATA-документ
            empty = empty_state(source_url)
            empty["generatedAt"] = now_iso
            empty["lastSourceCheckAt"] = now_iso
            empty["status"] = STATUS_NO_DATA
            empty["sourceStatus"] = "ERROR"
            empty["message"] = "Расписание ещё не загружено."
            doc = publish_document(empty)
            assert_valid_document(doc)
        new_state = fallback_state

    reporter.set_stage("сохранение состояния и публикация")
    try:
        # Сначала публикация (атомарная), затем состояние: при ошибке записи
        # опубликованный файл остаётся прежним целиком.
        save_json_atomic(out_path, doc)
        save_state(state_path, new_state)
    except Exception as exc:
        print(f"[КТИ] ОШИБКА записи: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return new_state, doc, 1

    return new_state, doc, 0


def _summary(doc: dict[str, Any], state_path: Path, out_path: Path) -> str:
    lines = [
        f"[КТИ] статус: {doc.get('status')} | источник: {doc.get('sourceStatus')}",
        f"[КТИ] сообщение: {doc.get('message')}",
    ]
    active = doc.get("active")
    if active:
        lines.append(
            f"[КТИ] active: {active['weekStart']}–{active['weekEnd']}, "
            f"групп: {len(active['groups'])}, занятий: {len(active['entries'])}"
        )
    else:
        lines.append("[КТИ] active: нет")
    nxt = doc.get("next")
    if nxt:
        lines.append(
            f"[КТИ] next: {nxt['weekStart']}–{nxt['weekEnd']}, "
            f"групп: {len(nxt['groups'])}, занятий: {len(nxt['entries'])}"
        )
    else:
        lines.append("[КТИ] next: нет")
    lines.append(f"[КТИ] последняя проверка источника: {doc.get('lastSourceCheckAt')}")
    lines.append(f"[КТИ] последняя успешная проверка: {doc.get('lastSuccessfulSourceCheckAt')}")
    if doc.get("diagnostics"):
        for d in doc["diagnostics"]:
            lines.append(f"[КТИ] диагностика: {d}")
    lines.append(f"[КТИ] состояние: {state_path}")
    lines.append(f"[КТИ] опубликовано: {out_path}")
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="kti_schedule.pipeline",
        description="КТИ Мобайл WEB: загрузка и публикация расписания",
    )
    p.add_argument("--state", required=True, help="файл состояния конвейера (state.json)")
    p.add_argument("--out", required=True, help="куда записать опубликованный schedule.json")
    p.add_argument("--pdf", help="локальный PDF вместо загрузки с сайта (для проверки)")
    p.add_argument("--url", action="append", help="URL для загрузки (можно несколько; по умолчанию основной и резервный)")
    p.add_argument("--source-url", default=DEFAULT_SOURCE_URL, help="URL источника в контракте данных")
    p.add_argument("--now", help="зафиксировать время ISO 8601 (для тестов)")
    p.add_argument("--progress-interval", type=float, default=30.0, help="интервал строк прогресса, сек")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    now = _parse_now(args.now)
    urls = tuple(args.url) if args.url else fetch_mod.DEFAULT_URLS
    reporter = ProgressReporter(interval=args.progress_interval)
    reporter.start()
    try:
        new_state, doc, code = run_pipeline(
            state_path=Path(args.state),
            out_path=Path(args.out),
            pdf_path=Path(args.pdf) if args.pdf else None,
            urls=urls,
            source_url=args.source_url,
            now=now,
            progress=reporter,
        )
    finally:
        reporter.stop()
    print(_summary(doc, Path(args.state), Path(args.out)), flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
