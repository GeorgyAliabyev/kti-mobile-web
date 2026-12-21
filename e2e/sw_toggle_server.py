#!/usr/bin/env python3
"""Тестовый сервер для проверки обновления service worker.

Отдаёт dist/ как обычно, но если существует файл-маркер, отдаёт sw.js
с изменённой версией оболочки — так E2E-тест имитирует выход новой версии.
Только для тестов; в поставку приложения не входит.
"""
from __future__ import annotations

import argparse
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class ToggleHandler(SimpleHTTPRequestHandler):
    marker = None

    def do_GET(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/sw.js" and self.marker and Path(self.marker).exists():
            source = (Path(self.directory) / "sw.js").read_text(encoding="utf-8")
            body = source.replace("const SHELL_VERSION = '1.0.3';", "const SHELL_VERSION = '1.0.3-test2';", 1)
            data = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)
            return
        return super().do_GET()

    def log_message(self, fmt, *args):
        pass


def main():
    root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(root / "dist"))
    ap.add_argument("--port", type=int, default=8093)
    ap.add_argument("--marker", required=True)
    args = ap.parse_args()
    ToggleHandler.marker = args.marker
    handler = functools.partial(ToggleHandler, directory=args.dir)
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
