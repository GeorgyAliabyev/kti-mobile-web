#!/usr/bin/env python3
"""Локальная проверка проекта: тесты Python-парсера и веб-модулей.

Использует уже установленные python3 и node (если node нет — честно сообщает
и завершается ошибкой, потому что веб-тесты обязательны).
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


def say(text: str) -> None:
    print(f"[КТИ проверка] {text}", flush=True)


def run_step(name: str, cmd: list[str], env: dict[str, str], cwd: Path, timeout: int) -> bool:
    started = time.monotonic()
    say(f"этап: {name}")
    print("  команда: " + " ".join(cmd), flush=True)
    try:
        proc = subprocess.Popen(cmd, cwd=str(cwd), env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        print(f"[КТИ проверка] ОШИБКА: не найдена программа {cmd[0]}", file=sys.stderr, flush=True)
        return False
    last_report = time.monotonic()
    lines: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
        lines.append(line)
        now = time.monotonic()
        if now - last_report >= 30:
            say(f"  {name}: идёт {now - started:.0f} с, строк вывода: {len(lines)}")
            last_report = now
        if now - started > timeout:
            proc.kill()
            print(f"[КТИ проверка] ОШИБКА: {name} превысил лимит {timeout} с", file=sys.stderr, flush=True)
            return False
    code = proc.wait()
    elapsed = dt.timedelta(seconds=int(time.monotonic() - started))
    if code != 0:
        print(f"[КТИ проверка] ОШИБКА: {name} завершился с кодом {code} ({elapsed})", file=sys.stderr, flush=True)
        return False
    say(f"  {name}: успешно ({elapsed})")
    return True


def main(argv=None) -> int:
    root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description="Проверка КТИ Мобайл WEB")
    ap.add_argument("--quick", action="store_true", help="только Python-тесты")
    args = ap.parse_args(argv)

    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(root / "parser"), str(root / "parser" / "tests")])
    env.setdefault("PYTHONIOENCODING", "utf-8")

    ok = run_step(
        "тесты парсера Python",
        [sys.executable, "-P", "-m", "unittest", "discover", "-s", "parser/tests", "-t", "parser/tests"],
        env, root, 300,
    )
    if ok and not args.quick:
        node = shutil.which("node") or shutil.which("node.exe")
        if not node:
            print("[КТИ проверка] ОШИБКА: не найден node (нужен Node.js 20+ для веб-тестов).", file=sys.stderr, flush=True)
            return 1
        tests = sorted(str(p.relative_to(root)) for p in (root / "web" / "tests").glob("*.test.mjs"))
        ok = run_step("веб-тесты (node --test)", [node, "--test", *tests], env, root, 300)
    if not ok:
        say("итог: ПРОВЕРКА НЕ ПРОЙДЕНА")
        return 1
    say("итог: все проверки пройдены")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
