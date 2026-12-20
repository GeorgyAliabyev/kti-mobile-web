#!/usr/bin/env python3
"""Упаковка поставки КТИ Мобайл WEB 1.0.0 в один ZIP.

Сначала собирает dist/ (tools/build.py), затем кладёт в архив исходники веб,
конвейер, тесты, фикстуры, документацию, лицензии, workflow, Windows-скрипты и
готовую сборку dist/. Исключает node_modules, reference/, .state/, .secrets/,
реальные PDF, ключи и результаты тестов. Внутри архива — SHA256SUMS.
"""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
import time
import zipfile
from pathlib import Path

VERSION = "1.0.0"
TOP = f"KTI_Mobile_Web_{VERSION}"

INCLUDE_FILES = [
    "README_RU.md",
    "DEPLOY_RU.md",
    "TEST_PLAN.md",
    "TEST_REPORT.md",
    "CHANGELOG.md",
    "THIRD_PARTY_NOTICES.md",
    "LICENSE",
    "requirements.txt",
    "package.json",
    "package-lock.json",
    "playwright.config.js",
    ".gitignore",
    ".editorconfig",
    "public/schedule.json",
]
INCLUDE_DIRS = ["web", "parser", "e2e", "tools", "docs", ".github/workflows", "dist"]

EXCLUDE_DIR_NAMES = {
    "__pycache__", ".pytest_cache", "node_modules", "test-results",
    "playwright-report", ".state", ".secrets", "reference",
}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".log", ".keystore", ".jks", ".p12"}
FORBIDDEN_PARTS = {"keystore", "secrets", ".env"}


def say(text: str) -> None:
    print(f"[КТИ упаковка] {text}", flush=True)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def collect(root: Path) -> list[Path]:
    files: list[Path] = []
    for rel in INCLUDE_FILES:
        p = root / rel
        if not p.is_file():
            raise SystemExit(f"[КТИ упаковка] ОШИБКА: отсутствует обязательный файл {rel}")
        files.append(p)
    for rel_dir in INCLUDE_DIRS:
        base = root / rel_dir
        if not base.is_dir():
            raise SystemExit(f"[КТИ упаковка] ОШИБКА: отсутствует каталог {rel_dir}")
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            rel_parts = p.relative_to(root).parts
            if any(part in EXCLUDE_DIR_NAMES for part in rel_parts):
                continue
            if p.suffix.lower() in EXCLUDE_SUFFIXES:
                continue
            if p.name == ".DS_Store":
                continue
            # Реальные PDF допустимы только в синтетических фикстурах.
            if p.suffix.lower() == ".pdf" and "fixtures/synthetic" not in "/".join(rel_parts):
                continue
            files.append(p)
    # Защита от утечек: никаких ключей/секретов/ссылок на reference.
    for p in files:
        rel = p.relative_to(root)
        low = [part.lower() for part in rel.parts]
        if any(bad in part for part in low for bad in FORBIDDEN_PARTS):
            raise SystemExit(f"[КТИ упаковка] ОШИБКА: запрещённый путь {rel}")
        if "reference" in low:
            raise SystemExit(f"[КТИ упаковка] ОШИБКА: путь из reference/ запрещён: {rel}")
    uniq = sorted(set(files), key=lambda p: p.relative_to(root).as_posix())
    return uniq


def main(argv=None) -> int:
    root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description="Упаковка КТИ Мобайл WEB в ZIP")
    ap.add_argument("--out", default=str(root / "release"))
    ap.add_argument("--no-build", action="store_true", help="не пересобирать dist/")
    args = ap.parse_args(argv)
    started = time.monotonic()

    say("этап 1 из 4: сборка dist/")
    if not args.no_build:
        code = subprocess.call([sys.executable, "-P", str(root / "tools" / "build.py")], cwd=str(root))
        if code != 0:
            print("[КТИ упаковка] ОШИБКА: сборка dist/ не удалась", file=sys.stderr, flush=True)
            return 1
    if not (root / "dist" / "schedule.json").is_file():
        print("[КТИ упаковка] ОШИБКА: нет dist/schedule.json — сначала выполните сборку", file=sys.stderr, flush=True)
        return 1

    say("этап 2 из 4: сбор списка файлов и проверка путей")
    files = collect(root)
    say(f"  файлов к упаковке: {len(files)}")

    sum_lines: list[str] = []
    for p in files:
        data = p.read_bytes()
        sum_lines.append(f"{sha256_bytes(data)}  {p.relative_to(root).as_posix()}")
    sums_bytes = ("\n".join(sum_lines) + "\n").encode("utf-8")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / f"{TOP}.zip"
    tmp_path = zip_path.with_suffix(".zip.tmp")

    say("этап 3 из 4: запись ZIP")
    with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for i, p in enumerate(files, 1):
            rel = p.relative_to(root).as_posix()
            zf.write(p, arcname=f"{TOP}/{rel}")
            if i % 50 == 0:
                say(f"  упаковано {i} из {len(files)}: {rel}")
        zf.writestr(f"{TOP}/SHA256SUMS", sums_bytes)

    say("этап 4 из 4: проверка архива и контрольная сумма")
    with zipfile.ZipFile(tmp_path) as zf:
        bad = zf.testzip()
        if bad is not None:
            print(f"[КТИ упаковка] ОШИБКА: повреждён файл в архиве: {bad}", file=sys.stderr, flush=True)
            tmp_path.unlink(missing_ok=True)
            return 1
        names = set(zf.namelist())
        for required in [
            f"{TOP}/dist/index.html",
            f"{TOP}/dist/schedule.json",
            f"{TOP}/README_RU.md",
            f"{TOP}/DEPLOY_RU.md",
            f"{TOP}/TEST_REPORT.md",
            f"{TOP}/SHA256SUMS",
            f"{TOP}/tools/build.cmd",
        ]:
            if required not in names:
                print(f"[КТИ упаковка] ОШИБКА: в архиве нет {required}", file=sys.stderr, flush=True)
                tmp_path.unlink(missing_ok=True)
                return 1
    tmp_path.replace(zip_path)
    zip_sha = sha256_bytes(zip_path.read_bytes())
    digest_path = zip_path.with_suffix(".zip.sha256")
    digest_path.write_text(f"{zip_sha}  {zip_path.name}\n", encoding="utf-8")

    elapsed = time.monotonic() - started
    say(f"готово: {zip_path}")
    say(f"  размер: {zip_path.stat().st_size / 1024:.1f} КБ, файлов: {len(files) + 1}")
    say(f"  SHA-256: {zip_sha}")
    say(f"  контрольная сумма: {digest_path}")
    say(f"  время: {elapsed:.1f} с")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
