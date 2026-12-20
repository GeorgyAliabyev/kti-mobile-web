#!/usr/bin/env python3
"""Локальный HTTP-сервер для проверки dist/ (только localhost, без file://).

Поддерживает монтирование в подпапку (--base /kti-mobile-web/) — как GitHub Pages.
Только стандартная библиотека Python. Остановка: Ctrl+C.
"""
from __future__ import annotations

import argparse
import functools
import os
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


class Handler(SimpleHTTPRequestHandler):
    base_prefix = "/"

    def do_GET(self):  # noqa: N802
        path = urlsplit(self.path).path
        base = self.base_prefix
        if base != "/":
            if path == "/":
                self.send_response(302)
                self.send_header("Location", base)
                self.end_headers()
                return
            if path == base.rstrip("/"):
                self.send_response(301)
                self.send_header("Location", base)
                self.end_headers()
                return
            if not path.startswith(base):
                self.send_error(404, "Not found (outside base path)")
                return
            # SimpleHTTPRequestHandler работает от корня каталога, поэтому
            # отрезаем префикс подпапки из пути запроса.
            stripped = "/" + path[len(base):]
            query = urlsplit(self.path).query
            self.path = stripped + ("?" + query if query else "")
        return super().do_GET()

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def log_message(self, fmt, *args):
        sys.stderr.write("[КТИ сервер] " + (fmt % args) + "\n")


def main(argv=None) -> int:
    root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description="Локальный сервер КТИ Мобайл WEB")
    ap.add_argument("--dir", default=str(root / "dist"))
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--base", default="/", help="префикс подпапки, например /kti-mobile-web/")
    args = ap.parse_args(argv)

    directory = Path(args.dir).resolve()
    if not (directory / "index.html").is_file():
        print(f"[КТИ сервер] ОШИБКА: нет {directory / 'index.html'}. Сначала выполните сборку.", file=sys.stderr)
        return 1
    base = args.base if args.base.startswith("/") else "/" + args.base
    if not base.endswith("/"):
        base += "/"

    handler_cls = functools.partial(Handler, directory=str(directory))
    Handler.base_prefix = base
    try:
        httpd = ThreadingHTTPServer((args.host, args.port), handler_cls)
    except OSError as exc:
        print(f"[КТИ сервер] ОШИБКА: не удалось занять {args.host}:{args.port}: {exc}", file=sys.stderr)
        return 1
    url = f"http://{args.host}:{httpd.server_address[1]}{base}"
    print(f"[КТИ сервер] каталог: {directory}", flush=True)
    print(f"[КТИ сервер] откройте: {url}", flush=True)
    print("[КТИ сервер] остановка: Ctrl+C", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[КТИ сервер] остановлен", flush=True)
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
