"""Загрузка PDF расписания с официального сайта.

Требования ТЗ §4: конечные тайм-ауты, ограниченные повторы с backoff,
User-Agent с именем проекта, no-cache/revalidate, проверка HTTP-кода,
проверка сигнатуры PDF, лимит 20 МиБ, обработка HTML вместо PDF, пустых
данных и сетевых сбоев. Сервер медленно отдаёт большое тело обычным GET,
поэтому при обрыве/тайм-ауте загрузчик переходит на параллельные Range-запросы.
"""
from __future__ import annotations

import re
import socket
import ssl
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Callable

USER_AGENT = "KTI-Mobile-Web/1.0.0 (+https://github.com/GeorgyAliabyev/kti-mobile-web)"
PRIMARY_URL = "https://kalachteh.ru/schedule/schedule.pdf"
BACKUP_URL = "https://www.kalachteh.ru/schedule/schedule.pdf"
DEFAULT_URLS = (PRIMARY_URL, BACKUP_URL)
MAX_PDF_BYTES = 20 * 1024 * 1024
READ_CHUNK = 64 * 1024
RANGE_CHUNK = 12_000
RANGE_WORKERS = 8
CONNECT_TIMEOUT = 15.0
READ_TIMEOUT = 12.0
FULL_GET_DEADLINE = 12.0
MAX_PROBE_BYTES = 1024
RETRIES_PER_STAGE = 3
BACKOFF_BASE = 0.8
MAX_BACKOFF = 6.0

CONTENT_RANGE_RE = re.compile(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", re.IGNORECASE)

ProgressCallback = Callable[[str, int, int | None], None]


@dataclass
class FetchResult:
    ok: bool
    pdf_bytes: bytes | None = None
    url: str | None = None
    final_url: str | None = None
    http_status: int | None = None
    content_type: str | None = None
    size: int | None = None
    method: str | None = None
    error: str | None = None
    attempts: list[str] = field(default_factory=list)


class _SourceError(Exception):
    pass


def _headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    h = {
        "User-Agent": USER_AGENT,
        "Accept": "application/pdf,application/octet-stream;q=0.9,*/*;q=0.1",
        "Cache-Control": "no-cache, no-store, max-age=0",
        "Pragma": "no-cache",
        "Connection": "close",
    }
    if extra:
        h.update(extra)
    return h


def _open(url: str, headers: dict[str, str], timeout: float):
    req = urllib.request.Request(url, headers=_headers(headers), method="GET")
    ctx = ssl.create_default_context()
    return urllib.request.urlopen(req, timeout=timeout, context=ctx)


def _looks_like_html(body: bytes, content_type: str) -> bool:
    if "html" in (content_type or "").lower():
        return True
    head = body[:512].lstrip().lower()
    return head.startswith(b"<!doctype html") or head.startswith(b"<html") or head.startswith(b"<head")


def _check_pdf_bytes(body: bytes, content_type: str) -> None:
    if not body:
        raise _SourceError("получен пустой ответ")
    if len(body) > MAX_PDF_BYTES:
        raise _SourceError(f"размер PDF превышает лимит 20 МиБ ({len(body)} байт)")
    if _looks_like_html(body, content_type):
        raise _SourceError("вместо PDF получена HTML-страница")
    if b"%PDF-" not in body[:1024]:
        raise _SourceError("ответ не является PDF (нет сигнатуры %PDF-)")


def _parse_content_range(value: str | None) -> tuple[int, int, int | None] | None:
    if not value:
        return None
    m = CONTENT_RANGE_RE.search(value)
    if not m:
        return None
    start, end = int(m.group(1)), int(m.group(2))
    total = None if m.group(3) == "*" else int(m.group(3))
    return start, end, total


def _probe_total(url: str, errors: list[str]) -> tuple[int, str | None]:
    """Range-зонд: узнаём полный размер и поддержку Range."""
    last_exc: Exception | None = None
    for attempt in range(1, RETRIES_PER_STAGE + 1):
        try:
            with _open(url, {"Range": "bytes=0-0"}, timeout=CONNECT_TIMEOUT) as resp:
                status = getattr(resp, "status", None) or resp.getcode()
                content_type = resp.headers.get("Content-Type")
                if status == 206:
                    cr = _parse_content_range(resp.headers.get("Content-Range"))
                    body = resp.read(MAX_PROBE_BYTES)
                    if cr is None or cr[2] is None:
                        raise _SourceError("сервер не сообщил полный размер в Content-Range")
                    start, end, total = cr
                    if start != 0 or total is None:
                        raise _SourceError("некорректный Content-Range")
                    if total <= 0:
                        raise _SourceError("пустой документ")
                    if total > MAX_PDF_BYTES:
                        raise _SourceError(f"размер PDF превышает лимит 20 МиБ ({total} байт)")
                    if len(body) < 1:
                        raise _SourceError("пустой ответ на Range-зонд")
                    return total, content_type
                if status == 200:
                    # Range не поддерживается — сообщаем -1, попробуем обычный GET
                    return -1, content_type
                raise _SourceError(f"HTTP {status} на Range-зонд")
        except urllib.error.HTTPError as exc:
            last_exc = exc
            try:
                exc.close()
            except Exception:
                pass
            errors.append(f"{url}: HTTP {exc.code} (Range-зонд, попытка {attempt})")
            if exc.code in (400, 401, 403, 404, 410):
                break
            if exc.code == 416:
                raise _SourceError("HTTP 416 на Range-зонд")
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError, _SourceError) as exc:
            last_exc = exc
            errors.append(f"{url}: {exc} (Range-зонд, попытка {attempt})")
        if attempt < RETRIES_PER_STAGE:
            time.sleep(min(MAX_BACKOFF, BACKOFF_BASE * (2 ** (attempt - 1))))
    raise _SourceError(f"Range-зонд не удался: {last_exc}")


def _download_range(
    url: str,
    total: int,
    progress: ProgressCallback | None,
    errors: list[str],
) -> bytes:
    chunks: dict[int, bytes] = {}
    starts = list(range(0, total, RANGE_CHUNK))
    lock_errors: list[str] = []

    def fetch_chunk(start: int) -> tuple[int, bytes]:
        end = min(total - 1, start + RANGE_CHUNK - 1)
        expected = end - start + 1
        last: Exception | None = None
        for attempt in range(1, RETRIES_PER_STAGE + 1):
            try:
                with _open(url, {"Range": f"bytes={start}-{end}"}, timeout=READ_TIMEOUT) as resp:
                    status = getattr(resp, "status", None) or resp.getcode()
                    if status != 206:
                        raise _SourceError(f"ожидался HTTP 206, получен {status}")
                    cr = _parse_content_range(resp.headers.get("Content-Range"))
                    if cr is not None and cr[0] != start:
                        raise _SourceError("сервер вернул чужой диапазон")
                    data = resp.read(expected + 1)
                    if len(data) != expected:
                        raise _SourceError(
                            f"фрагмент {start}-{end}: получено {len(data)} из {expected} байт"
                        )
                    return start, data
            except urllib.error.HTTPError as exc:
                last = exc
                try:
                    exc.close()
                except Exception:
                    pass
                if exc.code in (400, 401, 403, 404, 410, 416):
                    break
            except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError, _SourceError) as exc:
                last = exc
            if attempt < RETRIES_PER_STAGE:
                time.sleep(min(MAX_BACKOFF, BACKOFF_BASE * (2 ** (attempt - 1))))
        raise _SourceError(f"фрагмент {start}-{end} не загружен: {last}")

    done = 0
    with ThreadPoolExecutor(max_workers=RANGE_WORKERS) as pool:
        futures = {pool.submit(fetch_chunk, s): s for s in starts}
        for fut in as_completed(futures):
            try:
                start, data = fut.result()
            except Exception as exc:
                lock_errors.append(str(exc))
                # отменяем оставшиеся, чтобы не ждать впустую
                for f in futures:
                    f.cancel()
                break
            chunks[start] = data
            done += len(data)
            if progress:
                progress("download", min(done, total), total)
    if lock_errors:
        errors.extend(f"{url}: {e}" for e in lock_errors[:4])
        raise _SourceError(lock_errors[0])
    if len(chunks) != len(starts):
        raise _SourceError("загружены не все фрагменты PDF")
    body = b"".join(chunks[s] for s in starts)
    if len(body) != total:
        raise _SourceError(f"размер собранного PDF {len(body)} не совпал с ожидаемым {total}")
    return body


def _full_get(
    url: str,
    progress: ProgressCallback | None,
    errors: list[str],
) -> bytes:
    deadline = time.monotonic() + FULL_GET_DEADLINE
    with _open(url, None, timeout=min(CONNECT_TIMEOUT, READ_TIMEOUT)) as resp:
        status = getattr(resp, "status", None) or resp.getcode()
        content_type = resp.headers.get("Content-Type") or ""
        if status != 200:
            raise _SourceError(f"HTTP {status}")
        cl_header = resp.headers.get("Content-Length")
        try:
            total = int(cl_header) if cl_header else None
        except ValueError:
            total = None
        if total is not None and total > MAX_PDF_BYTES:
            raise _SourceError(f"размер PDF превышает лимит 20 МиБ ({total} байт)")
        parts: list[bytes] = []
        received = 0
        while True:
            if time.monotonic() > deadline:
                raise _SourceError(
                    f"обычная загрузка не уложилась в {FULL_GET_DEADLINE:.0f} с "
                    f"(получено {received} байт)"
                )
            try:
                chunk = resp.read(READ_CHUNK)
            except (socket.timeout, TimeoutError) as exc:
                raise _SourceError(f"тайм-аут чтения после {received} байт") from exc
            if not chunk:
                break
            parts.append(chunk)
            received += len(chunk)
            if received > MAX_PDF_BYTES:
                raise _SourceError("размер PDF превышает лимит 20 МиБ")
            if progress:
                progress("download", received, total)
            if total is not None and received >= total:
                break
        body = b"".join(parts)
        if total is not None and len(body) != total:
            raise _SourceError(f"ответ оборван: получено {len(body)} из {total} байт")
        _check_pdf_bytes(body, content_type)
        return body


def fetch_url(
    url: str,
    *,
    progress: ProgressCallback | None = None,
    errors: list[str] | None = None,
    force_range: bool = False,
) -> tuple[bytes, str, int | None, str | None, str]:
    """Возвращает (pdf_bytes, method, http_status, content_type, final_url)."""
    errs = errors if errors is not None else []
    if not force_range:
        try:
            body = _full_get(url, progress, errs)
            return body, "get", 200, "application/pdf", url
        except urllib.error.HTTPError as exc:
            try:
                exc.close()
            except Exception:
                pass
            errs.append(f"{url}: HTTP {exc.code} (обычная загрузка)")
            if exc.code in (401, 403, 404, 410):
                raise _SourceError(f"HTTP {exc.code}")
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError, _SourceError) as exc:
            errs.append(f"{url}: {exc} (обычная загрузка)")

    # Range-запасной путь: сначала зонд размера.
    total, content_type = _probe_total(url, errs)
    if total == -1:
        try:
            body = _full_get(url, progress, errs)
            return body, "get", 200, content_type, url
        except Exception as exc:
            errs.append(f"{url}: Range не поддерживается, обычная загрузка не удалась: {exc}")
            raise _SourceError("сервер не поддерживает Range, а обычная загрузка не удалась")
    body = _download_range(url, total, progress, errs)
    _check_pdf_bytes(body, content_type or "")
    return body, "range", 206, content_type, url


def fetch_pdf(
    urls: tuple[str, ...] | list[str] = DEFAULT_URLS,
    *,
    progress: ProgressCallback | None = None,
    retry_backoff: float = BACKOFF_BASE,
) -> FetchResult:
    """Пробует основной адрес, затем резервный. Возвращает FetchResult."""
    del retry_backoff  # backoff фиксирован константами модуля
    attempts: list[str] = []
    last_error: str | None = None
    for url in urls:
        try:
            body, method, status, ctype, final_url = fetch_url(url, progress=progress, errors=attempts)
            _check_pdf_bytes(body, ctype or "")
            if progress:
                progress("download_done", len(body), len(body))
            return FetchResult(
                ok=True,
                pdf_bytes=body,
                url=url,
                final_url=final_url,
                http_status=status,
                content_type=ctype,
                size=len(body),
                method=method,
                attempts=attempts,
            )
        except _SourceError as exc:
            last_error = str(exc)
            attempts.append(f"{url}: {exc}")
        except Exception as exc:  # непредвиденная ошибка сети
            last_error = f"{type(exc).__name__}: {exc}"
            attempts.append(f"{url}: {last_error}")
    return FetchResult(ok=False, error=last_error or "не удалось загрузить PDF", attempts=attempts)
