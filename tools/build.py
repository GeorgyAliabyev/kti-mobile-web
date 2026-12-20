#!/usr/bin/env python3
"""Сборка готового dist/ для публикации: web/ + public/schedule.json.

Только стандартная библиотека Python — работает и на Windows без доп. пакетов.
Пишет понятные строки этапов (в том числе для чтения скринридером).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

REQUIRED_WEB = [
    "index.html",
    "styles.css",
    "manifest.webmanifest",
    "sw.js",
    "js/app.js",
    "js/config.js",
    "js/time.js",
    "js/schedule-logic.js",
    "js/validation.js",
    "js/store.js",
    "js/net.js",
    "icons/icon-192.png",
    "icons/icon-512.png",
    "icons/apple-touch-icon.png",
    "icons/favicon-32.png",
]


def say(text: str) -> None:
    print(f"[КТИ сборка] {text}", flush=True)


def fail(text: str, code: int = 1) -> "NoReturn":  # type: ignore[name-defined]
    print(f"[КТИ сборка] ОШИБКА: {text}", file=sys.stderr, flush=True)
    raise SystemExit(code)


def main(argv=None) -> int:
    root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description="Сборка dist/ КТИ Мобайл WEB")
    ap.add_argument("--web", default=str(root / "web"))
    ap.add_argument("--public", default=str(root / "public"))
    ap.add_argument("--out", default=str(root / "dist"))
    args = ap.parse_args(argv)

    started = time.monotonic()
    web = Path(args.web)
    public = Path(args.public)
    out = Path(args.out)

    say("этап 1 из 4: проверка исходников")
    if not (web / "index.html").is_file():
        fail(f"не найден {web / 'index.html'}")
    missing = [rel for rel in REQUIRED_WEB if not (web / rel).is_file()]
    if missing:
        fail("не хватает файлов web/: " + ", ".join(missing))

    schedule = public / "schedule.json"
    if not schedule.is_file():
        fail(f"не найден {schedule}. Сначала получите расписание (см. DEPLOY_RU.md).")
    try:
        doc = json.loads(schedule.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        fail(f"schedule.json не читается как JSON: {exc}")
    if not isinstance(doc, dict) or doc.get("schemaVersion") != 1:
        fail("schedule.json не соответствует контракту: ожидается schemaVersion = 1")
    if doc.get("timezone") != "Europe/Moscow":
        fail("schedule.json: timezone должен быть Europe/Moscow")
    if doc.get("status") not in ("ACTIVE_CREATED", "ACTIVE_REPLACED", "ACTIVE_UNCHANGED",
                                 "NEXT_SAVED", "NEXT_REPLACED", "NEXT_UNCHANGED",
                                 "STALE_IGNORED", "PROMOTED", "SOURCE_ERROR",
                                 "REJECTED", "NO_DATA"):
        fail(f"schedule.json: неизвестный статус {doc.get('status')!r}")
    say(f"  schedule.json: статус {doc.get('status')}, проверка источника {doc.get('lastSourceCheckAt')}")

    say(f"этап 2 из 4: копирование web/ в {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".dist-", dir=str(out.parent)))
    try:
        shutil.copytree(web, tmp / "web", ignore=shutil.ignore_patterns("tests", "__pycache__", "*.pyc"))
        shutil.copy2(schedule, tmp / "web" / "schedule.json")
        say("этап 3 из 4: проверка результата")
        for rel in REQUIRED_WEB + ["schedule.json"]:
            if not (tmp / "web" / rel).is_file():
                fail(f"в сборке отсутствует {rel}")
        if (tmp / "web" / "schedule.json").stat().st_size > 20 * 1024 * 1024:
            fail("schedule.json больше 20 МБ")

        say("этап 4 из 4: атомарная замена dist/")
        backup = None
        if out.exists():
            backup = out.with_name(f".old-{os.getpid()}")
            if backup.exists():
                shutil.rmtree(backup)
            out.rename(backup)
        try:
            (tmp / "web").rename(out)
        except Exception:
            if backup is not None and not out.exists():
                backup.rename(out)
            raise
        if backup is not None:
            shutil.rmtree(backup, ignore_errors=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    files = sum(1 for _ in out.rglob("*") if _.is_file())
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    elapsed = dt.timedelta(seconds=int(time.monotonic() - started))
    say(f"готово: {out} | файлов: {files} | размер: {size / 1024:.1f} КБ | время: {elapsed}")
    say("локальный запуск: python3 -P tools/serve.py --dir dist")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
