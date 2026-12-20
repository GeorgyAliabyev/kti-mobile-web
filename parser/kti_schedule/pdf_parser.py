"""Детерминированный парсер официального PDF расписания КТИ.

Порт алгоритма Android ``LocalPdfScheduleParser.java`` (КТИ Мобайл 2.2.0)
на Python + pdfplumber (лицензия MIT). OCR, LLM и сетевые API не используются:
читается текстовый слой PDF вместе с координатами каждого символа, таблица
восстанавливается по геометрии:

* заголовки групп задают вертикальные столбцы;
* левый столбец «№ пары» задаёт строки занятий (номера 1–6), метки времени —
  необязательные метаданные;
* строки разбиваются на понедельник–субботу по повторяющейся последовательности
  номеров 1..6;
* текст внутри ячейки разделяется на предмет, кабинет и преподавателя.

Отличия от Android-эталона (по ТЗ веб-версии 1.0.0):
* допускается только одна страница (многолистный/изменённый формат отклоняется
  целиком, частичная публикация запрещена);
* предмет сохраняется ровно как напечатан, сокращения словарём не раскрываются;
* подгруппа извлекается, если в ячейке есть явные маркеры подгрупп;
* время занятия разбирается в startTime/endTime (HH:mm) и timeOriginal;
* отсутствующее время восстанавливается только по однозначному совпадению
  «та же дата + тот же номер пары», иначе остаётся null;
* диапазон дат берётся из текста документа и проверяется на согласованность.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field, asdict
from datetime import date, timedelta
from typing import Any

import pdfplumber

PARSER_VERSION = "1.0.0"
MAX_PAGES = 1
MAX_PDF_BYTES = 20 * 1024 * 1024

DAY_NAMES = ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота")
DAY_NAMES_LOWER = tuple(d.lower() for d in DAY_NAMES)

GROUP_PATTERN = re.compile(r"^[А-ЯЁA-Z][А-Яа-яЁёA-Za-z]{0,10}-\d{1,3}$")
TIME_PATTERN = re.compile(r"(\d{1,2}[.:]\d{2})\s*[-–—]\s*(\d{1,2}[.:]\d{2})")
MERGED_NUMBER_TIME_PATTERN = re.compile(
    r"^([1-6])(\d{1,2}[.:]\d{2}[-–—]\d{1,2}[.:]\d{2})$"
)
WEEK_PATTERN = re.compile(
    r"(?<!\d)(\d{2}\.\d{2}\.\d{4})\s*[-–—]\s*(\d{2}\.\d{2}\.\d{4})(?!\d)"
)
ROOM_PATTERN = re.compile(r"(?<!\d)(\d{3}(?:\s*/\s*\d{3})*)(?!\d)")
TEACHER_PATTERN = re.compile(
    r"([А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?\s+[А-ЯЁ]\.[А-ЯЁ]\.)"
)
SUBGROUP_MARKER = re.compile(r"^(?:подгруппа\s*)?([12])$", re.IGNORECASE)


class LayoutError(Exception):
    """Структура PDF не поддерживается или распознана неуверенно."""


@dataclass
class ParseResult:
    entries: list[dict[str, Any]]
    groups: list[str]
    weekStart: str
    weekEnd: str
    pdfSha256: str
    sourceTextLength: int
    diagnostics: list[str] = field(default_factory=list)


@dataclass
class _Atom:
    text: str
    x0: float
    x1: float
    y: float
    width: float
    height: float
    mcid: int | None = None

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2.0


@dataclass
class _Span:
    text: str
    x0: float
    x1: float
    y: float
    height: float

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2.0


@dataclass
class _Line:
    y: float
    total_weight: float = 0.0
    atoms: list[_Atom] = field(default_factory=list)

    def add(self, a: _Atom) -> None:
        w = max(1.0, a.width)
        if self.total_weight == 0.0:
            self.y = a.y
        else:
            self.y = (self.y * self.total_weight + a.y * w) / (self.total_weight + w)
        self.total_weight += w
        self.atoms.append(a)

    def _sorted(self) -> list[_Atom]:
        return sorted(self.atoms, key=lambda a: (a.x0, a.y))

    def text(self) -> str:
        out: list[str] = []
        prev_end = float("nan")
        prev_h = 0.0
        for atom in self._sorted():
            if not atom.text:
                continue
            if prev_end == prev_end:  # not NaN
                gap = atom.x0 - prev_end
                threshold = max(0.9, min(prev_h, atom.height) * 0.23)
                if gap > threshold and out and not out[-1].endswith(" "):
                    out.append(" ")
            out.append(atom.text)
            prev_end = atom.x1 if prev_end != prev_end else max(prev_end, atom.x1)
            prev_h = atom.height
        return cleanup("".join(out))

    def spans(self) -> list[_Span]:
        out: list[_Span] = []
        buf: list[str] = []
        x0 = x1 = h = 0.0
        prev_end = float("nan")
        prev_h = 0.0
        for atom in self._sorted():
            if not atom.text.strip():
                if buf:
                    out.append(_Span(cleanup("".join(buf)), x0, x1, self.y, h))
                    buf = []
                prev_end = float("nan")
                continue
            gap = 0.0 if prev_end != prev_end else atom.x0 - prev_end
            threshold = max(1.3, min(prev_h if prev_h > 0 else atom.height, atom.height) * 0.55)
            if buf and gap > threshold:
                out.append(_Span(cleanup("".join(buf)), x0, x1, self.y, h))
                buf = []
            if not buf:
                x0 = atom.x0
                h = atom.height
            buf.append(atom.text)
            x1 = atom.x1
            h = max(h, atom.height)
            prev_end = atom.x1
            prev_h = atom.height
        if buf:
            out.append(_Span(cleanup("".join(buf)), x0, x1, self.y, h))
        return out


@dataclass
class _GroupColumn:
    name: str
    center: float
    left: float
    right: float


@dataclass
class _Header:
    groups: list[_GroupColumn]
    y: float
    borders: list[tuple[float, float] | None] | None = None


@dataclass
class _RowMarker:
    y: float
    time: str
    day_index: int
    lesson_number: int


def cleanup(s: str | None) -> str:
    if not s:
        return ""
    return re.sub(r"\s+", " ", s.replace(" ", " ")).strip()


def compact(s: str | None) -> str:
    if not s:
        return ""
    return re.sub(r"\s+", "", s)


def parse_time_range(value: str | None) -> tuple[str | None, str | None, str]:
    """Возвращает (startTime HH:mm, endTime HH:mm, timeOriginal) или (None, None, '')."""
    if not value:
        return None, None, ""
    original = cleanup(value)
    compacted = compact(value)
    m = TIME_PATTERN.search(compacted)
    if not m:
        return None, None, ""
    start = _normalize_hhmm(m.group(1))
    end = _normalize_hhmm(m.group(2))
    if start is None or end is None:
        return None, None, ""
    original = f"{m.group(1).replace('.', ':')}-{m.group(2).replace('.', ':')}"
    return start, end, original


def _normalize_hhmm(t: str) -> str | None:
    m = re.fullmatch(r"(\d{1,2})[.:](\d{2})", t.strip())
    if not m:
        return None
    hh, mm = int(m.group(1)), int(m.group(2))
    if hh > 23 or mm > 59:
        return None
    return f"{hh:02d}:{mm:02d}"


def _pdf_sha256(pdf_bytes: bytes) -> str:
    return hashlib.sha256(pdf_bytes).hexdigest()


def parse_pdf_bytes(pdf_bytes: bytes, *, pdf_sha256: str | None = None) -> ParseResult:
    if not pdf_bytes or len(pdf_bytes) < 5:
        raise LayoutError("PDF расписания пуст или повреждён.")
    if len(pdf_bytes) > MAX_PDF_BYTES:
        raise LayoutError("PDF расписания превышает допустимый размер 20 МиБ.")
    if not pdf_bytes.lstrip()[:5] == b"%PDF-":
        raise LayoutError("Файл не является PDF (отсутствует сигнатура %PDF-).")

    sha = pdf_sha256 or _pdf_sha256(pdf_bytes)
    try:
        with pdfplumber.open(_BytesReader(pdf_bytes)) as pdf:
            if len(pdf.pages) < 1:
                raise LayoutError("В PDF расписания нет страниц.")
            if len(pdf.pages) > MAX_PAGES:
                raise LayoutError(
                    f"Формат PDF изменился: страниц {len(pdf.pages)}, ожидается одна."
                )
            page = pdf.pages[0]
            return _parse_page(page, sha)
    except LayoutError:
        raise
    except Exception as exc:  # pdfminer/pdfplumber ошибки чтения
        raise LayoutError(f"Не удалось прочитать PDF расписания: {exc}") from exc


class _BytesReader:
    """Адаптер байтов к файловому объекту (pdfplumber принимает путь или file-like)."""

    def __init__(self, data: bytes) -> None:
        import io

        self._io = io.BytesIO(data)

    def __getattr__(self, item: str) -> Any:
        return getattr(self._io, item)


def _parse_page(page: Any, pdf_sha256: str) -> ParseResult:
    raw_text = page.extract_text() or ""
    chars = page.chars
    if len(chars) < 100:
        raise LayoutError("В PDF не найден текстовый слой расписания.")
    if not chars:
        raise LayoutError("В PDF не найден текстовый слой расписания.")
    validate_day_headings(raw_text + "\n" + vertical_column_text(chars))

    page_width, page_height = float(page.width), float(page.height)
    rotation = int(page.rotation or 0) % 360
    if rotation in (90, 270):
        # pdfplumber отдаёт координаты уже в системе отображаемой (повёрнутой)
        # страницы; ширина/высота при этом тоже поменяны местами.
        page_width, page_height = page_height, page_width

    atoms = normalize_atoms(chars)
    spans = build_word_spans(atoms)

    header = detect_group_header(spans, page_width)
    header.borders = detect_column_borders(page, header)
    rows = detect_rows(spans, header, page_height)
    edges = row_edges(rows, header.y, page_height)

    week = parse_week(raw_text)
    entries: list[dict[str, Any]] = []
    diagnostics: list[str] = []

    for row_index, marker in enumerate(rows):
        top = edges[row_index]
        bottom = edges[row_index + 1]
        day_index = marker.day_index
        lesson_number = marker.lesson_number
        day_name = DAY_NAMES[day_index - 1]
        entry_date = (week_start_date(week) + timedelta(days=day_index - 1)).isoformat()
        start_time, end_time, time_original = parse_time_range(marker.time)

        for group_index, group in enumerate(header.groups):
            bounds = header.borders[group_index] if header.borders else None
            cell_blocks = extract_cell(atoms, group.left, group.right, top, bottom, exact_bounds=bounds)
            if not cell_blocks:
                continue
            for block_index, cell in enumerate(cell_blocks):
                if not cell["subject"]:
                    continue
                entries.append(
                    {
                        "groupName": group.name,
                        "date": entry_date,
                        "dayIndex": day_index,
                        "dayName": day_name,
                        "lessonNumber": lesson_number,
                        "startTime": start_time,
                        "endTime": end_time,
                        "timeOriginal": time_original,
                        "subject": cell["subject"],
                        "room": cell["room"],
                        "teacher": cell["teacher"],
                        "subgroup": cell["subgroup"],
                        "_sequence": block_index,
                    }
                )

    if len(header.groups) < 3:
        raise LayoutError("Не удалось определить список учебных групп.")
    if len(entries) < len(header.groups):
        raise LayoutError(
            "Таблица распознана неполно; сохранённое расписание не будет заменено."
        )

    # Восстановление отсутствующего времени: только по однозначным совпадениям
    # «та же дата + тот же номер пары» среди уже разобранных записей.
    known: dict[tuple[str, int], set[tuple[str, str]]] = {}
    for e in entries:
        if e["startTime"] and e["endTime"]:
            known.setdefault((e["date"], e["lessonNumber"]), set()).add(
                (e["startTime"], e["endTime"])
            )
    restored_rows: set[tuple[str, int]] = set()
    for e in entries:
        if not e["startTime"] or not e["endTime"]:
            candidates = known.get((e["date"], e["lessonNumber"]), set())
            if len(candidates) == 1:
                st, en = next(iter(candidates))
                e["startTime"], e["endTime"] = st, en
                restored_rows.add((e["date"], e["lessonNumber"]))
            else:
                e["startTime"], e["endTime"] = None, None
    if restored_rows:
        diagnostics.append(
            "Время восстановлено по той же дате и номеру пары: "
            + ", ".join(sorted(f"{d} пара {n}" for d, n in restored_rows))
        )
    missing_rows = sorted(
        {
            (e["date"], e["lessonNumber"])
            for e in entries
            if not e["startTime"] or not e["endTime"]
        }
    )
    if missing_rows:
        diagnostics.append(
            "Время неизвестно: "
            + ", ".join(f"{d} пара {n}" for d, n in missing_rows)
        )

    # Стабильные идентификаторы: группа+дата+номер+подгруппа (+ порядковый
    # номер при нескольких занятиях с одинаковым ключом).
    seq_counter: dict[str, int] = {}
    for e in entries:
        base = f"{e['groupName']}|{e['date']}|{e['lessonNumber']}|{e['subgroup']}"
        n = seq_counter.get(base, 0)
        seq_counter[base] = n + 1
        e["entryId"] = base if n == 0 else f"{base}#{n + 1}"
        e.pop("_sequence", None)

    entries.sort(key=entry_sort_key)
    groups = [g.name for g in header.groups]

    return ParseResult(
        entries=entries,
        groups=groups,
        weekStart=week[0].isoformat(),
        weekEnd=week[1].isoformat(),
        pdfSha256=pdf_sha256,
        sourceTextLength=len(raw_text),
        diagnostics=diagnostics,
    )


def entry_sort_key(e: dict[str, Any]) -> tuple:
    return (
        e["date"],
        e["lessonNumber"],
        e["groupName"],
        e.get("subgroup") or "",
        e.get("entryId") or "",
    )


def normalize_atoms(chars: list[dict[str, Any]]) -> list[_Atom]:
    out: list[_Atom] = []
    for ch in chars:
        text = ch.get("text")
        if not text:
            continue
        x0, x1 = float(ch["x0"]), float(ch["x1"])
        top, bottom = float(ch["top"]), float(ch["bottom"])
        y = bottom  # база отчёта — нижняя граница символа (аналог yDirAdj PDFBox)
        out.append(
            _Atom(text, x0, x1, y, max(0.01, x1 - x0), max(0.01, bottom - top), ch.get("mcid"))
        )
    return out


def build_lines(atoms: list[_Atom], tolerance: float = 0.35) -> list[_Line]:
    # Копируем и сортируем по (y, x), как Android.
    ordered = sorted(atoms, key=lambda a: (a.y, a.x0))
    lines: list[_Line] = []
    for a in ordered:
        if not a.text.strip():
            continue
        best: _Line | None = None
        best_d = float("inf")
        for line in reversed(lines):
            d = abs(line.y - a.y)
            if d <= tolerance and d < best_d:
                best = line
                best_d = d
            if line.y < a.y - (tolerance + 2.0):
                break
        if best is None:
            best = _Line(a.y)
            lines.append(best)
        best.add(a)
    lines.sort(key=lambda ln: ln.y)
    return lines


def filter_overlapping_atoms(atoms: list[_Atom]) -> list[_Atom]:
    """Убирает невидимые «призрачные» символы, наложенные на реальные.

    В живых PDF встречаются обрезанные фрагменты текста из другого
    помеченного фрагмента (mcid), лежащие поверх настоящей строки: например,
    «м»/«.» поверх «Индив.проект». Внутри одной строки настоящие символы не
    перекрываются; при горизонтальном перекрытии больше половины ширины
    оставляем символ из более длинного фрагмента mcid.
    """
    if len(atoms) < 2:
        return atoms
    counts: dict[Any, int] = {}
    for a in atoms:
        key = ("mcid", a.mcid) if a.mcid is not None else ("atom", id(a))
        counts[key] = counts.get(key, 0) + 1
    def key_of(a: _Atom) -> Any:
        return ("mcid", a.mcid) if a.mcid is not None else ("atom", id(a))
    keep = [True] * len(atoms)
    order = sorted(range(len(atoms)), key=lambda i: atoms[i].x0)
    for ii, i in enumerate(order):
        if not keep[i]:
            continue
        a = atoms[i]
        for j in order[ii + 1 :]:
            if not keep[j]:
                continue
            b = atoms[j]
            if b.x0 >= a.x1 - 0.2:
                break
            if key_of(a) == key_of(b):
                continue
            overlap = min(a.x1, b.x1) - max(a.x0, b.x0)
            if overlap > 0.5 * min(a.width, b.width):
                ca, cb = counts[key_of(a)], counts[key_of(b)]
                if ca < cb or (ca == cb and a.x0 >= b.x0):
                    keep[i] = False
                    break
                keep[j] = False
    return [a for i, a in enumerate(atoms) if keep[i]]


def build_word_spans(atoms: list[_Atom]) -> list[_Span]:
    spans: list[_Span] = []
    for line in build_lines(atoms):
        spans.extend(line.spans())
    return spans


def detect_group_header(spans: list[_Span], page_width: float) -> _Header:
    candidates: list[_Span] = []
    for s in spans:
        t = cleanup(s.text)
        if GROUP_PATTERN.match(t) and s.cx > page_width * 0.05:
            candidates.append(_Span(t, s.x0, s.x1, s.y, s.height))
    if not candidates:
        raise LayoutError("В PDF не найдены названия учебных групп.")

    best: list[_Span] = []
    for pivot in candidates:
        same_line = [s for s in candidates if abs(s.y - pivot.y) <= 3.0]
        if len(same_line) > len(best):
            best = same_line
    best.sort(key=lambda s: s.cx)

    unique: list[_Span] = []
    seen_names: set[str] = set()
    for s in best:
        if s.text in seen_names:
            continue
        seen_names.add(s.text)
        if unique and abs(s.cx - unique[-1].cx) < 4.0:
            continue
        unique.append(s)
    if len(unique) < 3:
        raise LayoutError("Не удалось восстановить строку с группами.")

    groups: list[_GroupColumn] = []
    for i, s in enumerate(unique):
        center = s.cx
        if i == 0:
            nxt = unique[i + 1].cx
            left = center - (nxt - center) / 2.0
        else:
            left = (unique[i - 1].cx + center) / 2.0
        if i == len(unique) - 1:
            prev = unique[i - 1].cx
            right = center + (center - prev) / 2.0
        else:
            right = (center + unique[i + 1].cx) / 2.0
        groups.append(_GroupColumn(s.text, center, left, right))
    y = sum(s.y for s in unique) / len(unique)
    return _Header(groups, y)


def detect_rows(spans: list[_Span], header: _Header, page_height: float) -> list[_RowMarker]:
    first_left = header.groups[0].left

    time_spans: list[_Span] = []
    number_candidates: list[_Span] = []

    for s in spans:
        if not (s.y > header.y and s.cx < first_left):
            continue
        t = compact(s.text)
        if not t:
            continue
        tm = TIME_PATTERN.search(t)
        if tm:
            time_spans.append(_Span(tm.group(0), s.x0, s.x1, s.y, s.height))
            mm = MERGED_NUMBER_TIME_PATTERN.match(t)
            if mm:
                # Слитая строка вида «515.20-16.45»: номер пары 5 и время
                # 15.20–16.45. Номер берём из того же спана, но координата
                # центра — начало спана (номер стоит левее времени).
                char_w = (s.x1 - s.x0) / max(1, len(s.text))
                number_candidates.append(
                    _Span(mm.group(1), s.x0, s.x0 + char_w, s.y, s.height)
                )
            continue
        if re.fullmatch(r"[1-6]", t):
            number_candidates.append(_Span(t, s.x0, s.x1, s.y, s.height))

    time_spans.sort(key=lambda v: v.y)

    if not number_candidates:
        raise LayoutError("В PDF не найден столбец с номерами пар.")

    best_cluster: list[_Span] | None = None
    best_score = -10**9
    for pivot in number_candidates:
        cluster = [s for s in number_candidates if abs(s.cx - pivot.cx) <= 4.5]
        cluster = unique_by_y(cluster, 2.2)
        cluster.sort(key=lambda v: v.y)
        stats = sequence_stats(cluster)
        score = (
            len(cluster) * 3
            - abs(stats["day_count"] - 6) * 25
            - stats["non_increasing"] * 20
        )
        if stats["day_count"] == 6:
            score += 60
        if stats["starts_with_one"] >= 5:
            score += 15
        if score > best_score:
            best_score = score
            best_cluster = cluster

    if not best_cluster or len(best_cluster) < 12:
        raise LayoutError("Не удалось восстановить строки занятий по номерам пар.")

    rows: list[_RowMarker] = []
    day_index = 1
    previous_lesson = 0
    seen_day_starts = 0
    lessons_by_day: list[set[int]] = [set() for _ in range(6)]

    for number_span in best_cluster:
        t = compact(number_span.text)
        if not re.fullmatch(r"[1-6]", t):
            continue
        lesson_number = int(t)
        if previous_lesson > 0 and lesson_number <= previous_lesson:
            day_index += 1
        if lesson_number == 1:
            seen_day_starts += 1
        if day_index < 1 or day_index > 6:
            raise LayoutError("Не удалось разделить таблицу на шесть учебных дней.")
        if lesson_number in lessons_by_day[day_index - 1]:
            raise LayoutError(
                f"В дне {day_index} повторяется номер пары {lesson_number}."
            )
        lessons_by_day[day_index - 1].add(lesson_number)
        time_text = nearest_time(time_spans, number_span.y, 6.0)
        rows.append(_RowMarker(number_span.y, time_text, day_index, lesson_number))
        previous_lesson = lesson_number

    if day_index != 6 or seen_day_starts < 5:
        raise LayoutError("Не удалось уверенно определить шесть блоков понедельник–суббота.")
    for i in range(6):
        if not lessons_by_day[i]:
            raise LayoutError(f"Не найдены строки занятий для дня: {DAY_NAMES[i]}.")
        prev = 0
        for n in sorted(lessons_by_day[i]):
            if n < 1 or n > 6 or n <= prev:
                raise LayoutError(f"Номера пар в дне {DAY_NAMES[i]} идут в неожиданном порядке.")
            prev = n

    if len(rows) < 18 or len(rows) > 36:
        raise LayoutError(f"Необычное число строк занятий: {len(rows)}.")
    return rows


def unique_by_y(spans: list[_Span], tolerance: float) -> list[_Span]:
    ordered = sorted(spans, key=lambda v: v.y)
    out: list[_Span] = []
    for s in ordered:
        if not out or abs(s.y - out[-1].y) > tolerance:
            out.append(s)
    return out


def sequence_stats(spans: list[_Span]) -> dict[str, int]:
    days = 1 if spans else 0
    previous = 0
    starts = 0
    bad = 0
    for s in spans:
        t = compact(s.text)
        if not re.fullmatch(r"\d+", t):
            continue
        n = int(t)
        if n == 1:
            starts += 1
        if previous > 0 and n <= previous:
            days += 1
            if n != 1:
                bad += 1
        previous = n
    return {"day_count": days, "starts_with_one": starts, "non_increasing": bad}


def nearest_time(times: list[_Span], y: float, tolerance: float) -> str:
    best: _Span | None = None
    best_d = float("inf")
    for t in times:
        d = abs(t.y - y)
        if d <= tolerance and d < best_d:
            best = t
            best_d = d
        if t.y > y + tolerance:
            break
    return compact(best.text) if best else ""


def row_edges(rows: list[_RowMarker], header_y: float, page_height: float) -> list[float]:
    """Верхние и нижние границы строк (len(rows)+1 значений).

    Граница между строками смещена чуть ниже середины (0.58 интервала):
    мелкие пометки вроде «ДЗ» набраны ниже базовой линии преподавателя и
    визуально относятся к верхней строке.
    """
    edges: list[float] = []
    if not rows:
        return edges
    first_gap = rows[1].y - rows[0].y if len(rows) > 1 else 19.0
    edges.append(max(header_y + 2.0, rows[0].y - first_gap * 0.48))
    for i in range(1, len(rows)):
        gap = rows[i].y - rows[i - 1].y
        edges.append(rows[i - 1].y + gap * 0.58)
    last_gap = rows[-1].y - rows[-2].y if len(rows) > 1 else 19.0
    edges.append(min(page_height, rows[-1].y + last_gap * 0.58))
    return edges


def detect_column_borders(page: Any, header: _Header) -> list[tuple[float, float] | None] | None:
    """Точные границы столбцов групп из вертикальных линий таблицы.

    Если векторных линий нет (нестандартная вёрстка), возвращает None —
    тогда используются середины между центрами заголовков групп.
    """
    verticals: list[tuple[float, float]] = []
    for obj in list(getattr(page, "rects", None) or []) + list(getattr(page, "lines", None) or []):
        try:
            x0, x1 = float(obj["x0"]), float(obj["x1"])
            top, bottom = float(obj["top"]), float(obj["bottom"])
        except (KeyError, TypeError, ValueError):
            continue
        if abs(x1 - x0) <= 3.0 and (bottom - top) > 10.0 and bottom > header.y + 5.0:
            verticals.append(((x0 + x1) / 2.0, bottom - top))
    if not verticals:
        return None
    verticals.sort()
    clusters: list[list[float]] = []
    for x, h in verticals:
        if clusters and abs(x - clusters[-1][0]) <= 1.5:
            clusters[-1][1] += h
            clusters[-1][2] = x
        else:
            clusters.append([x, h, x])
    xs = sorted((c[0] + c[2]) / 2.0 for c in clusters if c[1] > 100.0)
    if len(xs) < 4:
        return None
    out: list[tuple[float, float] | None] = []
    for g in header.groups:
        left_candidates = [x for x in xs if x < g.center - 1.0]
        right_candidates = [x for x in xs if x > g.center + 1.0]
        if not left_candidates or not right_candidates:
            out.append(None)
            continue
        left = max(left_candidates)
        right = min(right_candidates)
        if right - left < 20.0:
            out.append(None)
        else:
            out.append((left, right))
    return out


SERVICE_TOKENS = {"дз", "д/з", "подгруппа 1", "подгруппа 2"}


def _is_service_line(text: str) -> bool:
    t = cleanup(text).lower()
    return t in SERVICE_TOKENS


def _line_height(line: _Line) -> float:
    return max((a.height for a in line.atoms), default=0.0)


def extract_cell(
    atoms: list[_Atom],
    left: float,
    right: float,
    top: float,
    bottom: float,
    exact_bounds: tuple[float, float] | None = None,
) -> list[dict[str, str]]:
    """Возвращает список занятий ячейки (обычно одно)."""
    if exact_bounds is not None:
        bl, br = exact_bounds
        # Символ принадлежит ячейке, если он начат внутри её границ:
        # так сохраняется последняя буква, чуть выходящая за правую линию,
        # и не попадает первый символ соседнего столбца.
        selected = [
            a for a in atoms
            if bl + 0.2 < a.x0 < br - 0.2 and top <= a.y < bottom
        ]
    else:
        inset = max(0.35, (right - left) * 0.006)
        selected = [
            a for a in atoms
            if left + inset <= a.x0 < right - inset and top <= a.y < bottom
        ]
    if not selected:
        return []

    lines = []
    for ln in build_lines(selected):
        ln.atoms = filter_overlapping_atoms(ln.atoms)
        if cleanup(ln.text()):
            lines.append(ln)
    if not lines:
        return []

    # Разбиение на блоки подгрупп: строка-маркер «1»/«2» («Подгруппа 1»)
    # начинает новый блок. Если маркеров нет — один блок с subgroup="".
    blocks: list[tuple[str, list[_Line]]] = []
    current_subgroup = ""
    current_lines: list[_Line] = []
    has_markers = False
    for line in lines:
        t = cleanup(line.text())
        m = SUBGROUP_MARKER.match(t)
        if m:
            if current_lines or blocks or current_subgroup:
                blocks.append((current_subgroup, current_lines))
            current_subgroup = m.group(1)
            current_lines = []
            has_markers = True
        else:
            current_lines.append(line)
    blocks.append((current_subgroup, current_lines))

    out: list[dict[str, str]] = []
    for subgroup, lines_ in blocks:
        parsed = _parse_block(lines_, subgroup if has_markers else "")
        if parsed and parsed["subject"]:
            out.append(parsed)
    return out


def _parse_block(lines_: list[_Line], subgroup: str) -> dict[str, str] | None:
    # Основная строка — предмет: крупный шрифт (высота символов больше,
    # чем у аудитории и преподавателя), не фамилия с инициалами и не
    # служебная пометка вроде «ДЗ».
    best: tuple[float, int, int] | None = None
    for i, line in enumerate(lines_):
        t = cleanup(line.text())
        if not contains_letter(t) or is_teacher_only(t) or _is_service_line(t):
            continue
        h = _line_height(line)
        letters = sum(1 for ch in t if ch.isalpha())
        if best is None or h > best[0] + 0.3 or (abs(h - best[0]) <= 0.3 and letters > best[1]):
            best = (h, letters, i)
    if best is None:
        return None
    subject_index = best[2]

    main_line = lines_[subject_index]
    main = cleanup(main_line.text())
    parts = parse_main_line(main)
    if not parts["subject"]:
        return None

    room = parts["room"]
    if not room:
        # Аудитория обычно набрана меньшим кеглем и слегка приподнята над
        # базовой линией предмета; ищем её в ближайшей строке без букв.
        room_candidates: list[tuple[float, str]] = []
        for i, line in enumerate(lines_):
            if i == subject_index:
                continue
            t = cleanup(line.text())
            if not t or contains_letter(t) or _is_service_line(t):
                continue
            m = ROOM_PATTERN.search(t)
            if m:
                room_candidates.append((abs(line.y - main_line.y), re.sub(r"\s*/\s*", "/", m.group(1))))
        if room_candidates:
            room_candidates.sort(key=lambda p: p[0])
            room = room_candidates[0][1]

    teacher_parts: list[str] = []
    for i, ln in enumerate(lines_):
        if i <= subject_index:
            continue
        t = cleanup(ln.text())
        if not t or _is_service_line(t):
            continue
        # Служебные пометки прописными («ЭКЗАМЕН», «ЗАЧЕТ») — не преподаватель.
        if re.fullmatch(r"[А-ЯЁ ]{3,}", t):
            continue
        teacher_parts.append(t)
    teacher_source = " ".join(teacher_parts)
    teacher = extract_teachers(teacher_source)
    return {
        "subject": parts["subject"],
        "room": room,
        "teacher": teacher,
        "subgroup": subgroup,
    }


def parse_main_line(line: str) -> dict[str, str]:
    normalized = cleanup(line)
    m = ROOM_PATTERN.search(normalized)
    if m:
        subject = cleanup(normalized[: m.start()])
        room = re.sub(r"\s*/\s*", "/", m.group(1))
        return {"subject": clean_subject(subject), "room": room}
    subject = clean_subject(normalized)
    if not contains_letter(subject):
        return {"subject": "", "room": ""}
    return {"subject": subject, "room": ""}


def clean_subject(subject: str) -> str:
    s = cleanup(subject)
    s = re.sub(r"^\d+\s+", "", s).strip()
    # Слитый маркер подгруппы в конце названия: «Русский яз1» -> «Русский яз».
    s = re.sub(r"(?<=[А-ЯЁA-Z])([12])$", "", s, flags=re.IGNORECASE).strip()
    return s


def extract_teachers(text: str) -> str:
    if not text or not text.strip():
        return ""
    names: list[str] = []
    for m in TEACHER_PATTERN.finditer(text):
        n = cleanup(m.group(1))
        if n not in names:
            names.append(n)
    if names:
        return ", ".join(names)
    fallback = re.sub(r"(?:^|\s)\d{1,2}(?=$|\s)", " ", text)
    for token in ("ДЗ", "д/з"):
        fallback = re.sub(rf"(?:^|\s){re.escape(token)}(?=$|\s)", " ", fallback)
    fallback = cleanup(fallback)
    return "" if fallback.lower() in SERVICE_TOKENS else fallback


def contains_letter(s: str) -> bool:
    return any(ch.isalpha() for ch in (s or ""))


def is_teacher_only(s: str) -> bool:
    m = TEACHER_PATTERN.search(s)
    if not m:
        return False
    remaining = (s[: m.start()] + " " + s[m.end() :]).strip()
    return remaining == "" or bool(TEACHER_PATTERN.search(remaining))


def vertical_column_text(chars: list[dict[str, Any]]) -> str:
    """Текст повёрнутых/вертикальных подписей (дни недели слева в таблице).

    В живом PDF названия дней набраны вертикально, буквы стоят друг под
    другом в одном столбце и в обычном потоке extract_text идут в обратном
    порядке. Собираем каждый узкий столбец снизу вверх и сверху вниз.
    """
    buckets: dict[int, list[dict[str, Any]]] = {}
    for ch in chars:
        t = ch.get("text") or ""
        if not t.strip():
            continue
        key = round(float(ch["x0"]) / 2.0)
        buckets.setdefault(key, []).append(ch)
    parts: list[str] = []
    for key in sorted(buckets):
        col = sorted(buckets[key], key=lambda c: float(c["top"]))
        parts.append("".join(c["text"] for c in col))
        parts.append("".join(c["text"] for c in reversed(col)))
    return "\n".join(parts)


def validate_day_headings(raw_text: str) -> None:
    upper = (raw_text or "").upper()
    for day in DAY_NAMES:
        if day.upper() not in upper:
            raise LayoutError(f"В PDF не найден заголовок дня: {day}.")


def parse_week(raw_text: str) -> tuple[date, date]:
    m = WEEK_PATTERN.search(raw_text or "")
    if not m:
        raise LayoutError("Не удалось определить даты недели в PDF.")
    try:
        start = date(int(m.group(1)[6:10]), int(m.group(1)[3:5]), int(m.group(1)[0:2]))
        end = date(int(m.group(2)[6:10]), int(m.group(2)[3:5]), int(m.group(2)[0:2]))
    except ValueError as exc:
        raise LayoutError("Не удалось прочитать даты недели в PDF.", ) from exc
    if end < start or (end - start).days != 5:
        raise LayoutError("Диапазон дат в PDF должен охватывать понедельник–субботу.")
    if start.isoweekday() != 1 or end.isoweekday() != 6:
        raise LayoutError("Даты недели в PDF не соответствуют понедельнику–субботе.")
    return start, end


def week_start_date(week: tuple[date, date]) -> date:
    return week[0]


def result_to_week_dict(result: ParseResult, *, changed_at: str, week: dict | None = None) -> dict[str, Any]:
    """Собирает неделю по контракту данных."""
    from .semantics import semantic_sha256

    week_obj: dict[str, Any] = {
        "weekStart": result.weekStart,
        "weekEnd": result.weekEnd,
        "pdfSha256": result.pdfSha256,
        "semanticSha256": "",
        "changedAt": changed_at,
        "groups": list(result.groups),
        "entries": [dict(e) for e in result.entries],
    }
    week_obj["semanticSha256"] = semantic_sha256(week_obj)
    return week_obj


def asdict_result(result: ParseResult) -> dict[str, Any]:
    return asdict(result)
