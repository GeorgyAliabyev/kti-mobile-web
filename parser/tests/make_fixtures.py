#!/usr/bin/env python3
"""Генератор синтетических PDF-фикстур для тестов парсера.

Фикстуры — синтетические (не выдаются за живые документы с сайта).
Перегенерация (нужны reportlab и шрифт DejaVu с кириллицей):

    python -P parser/tests/make_fixtures.py

PDF-файлы сохраняются в parser/fixtures/synthetic/ и коммитятся в репозиторий,
поэтому для запуска тестов reportlab и шрифты не нужны.
"""
from __future__ import annotations

import sys
from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

FONT_DIRS = [
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/dejavu"),
    Path("/usr/share/fonts/truetype/liberation"),
]
OUT_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "synthetic"


def find_font(names: list[str]) -> Path:
    for d in FONT_DIRS:
        for n in names:
            p = d / n
            if p.exists():
                return p
    raise SystemExit("Не найден шрифт с кириллицей (DejaVu Sans)")


def register_fonts() -> None:
    regular = find_font(["DejaVuSans.ttf", "LiberationSans-Regular.ttf"])
    bold = find_font(["DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"])
    pdfmetrics.registerFont(TTFont("KtiSans", str(regular)))
    pdfmetrics.registerFont(TTFont("KtiSans-Bold", str(bold)))


class PageBuilder:
    def __init__(self, path: Path, width: float, height: float, week_text: str,
                 day_split: bool = False):
        self.path = path
        self.width = width
        self.height = height
        self.c = canvas.Canvas(str(path), pagesize=(width, height))
        self.c.setTitle("КТИ — синтетическая фикстура расписания")
        self.c.setAuthor("KTI Mobile Web tests")
        # Координаты ниже задаются сверху страницы (t); reportlab рисует снизу.
        self.text(40, 28, week_text, "KtiSans-Bold", 11)
        if not day_split:
            self.text(
                40, 48,
                "Понедельник   Вторник   Среда   Четверг   Пятница   Суббота",
                "KtiSans", 8,
            )

    def y(self, t: float) -> float:
        return self.height - t

    def text(self, x: float, t: float, s: str, font: str, size: float) -> None:
        self.c.setFont(font, size)
        self.c.drawString(x, self.y(t), s)

    def centered(self, cx: float, t: float, s: str, font: str, size: float) -> None:
        w = pdfmetrics.stringWidth(s, font, size)
        self.text(cx - w / 2.0, t, s, font, size)

    def line(self, x: float, top: float, bottom: float) -> None:
        self.c.setLineWidth(0.5)
        self.c.line(x, self.y(top), x, self.y(bottom))

    def save(self) -> None:
        self.c.showPage()
        self.c.save()


def draw_table(
    path: Path,
    *,
    week_text: str,
    days: list[str],
    group_centers: list[tuple[str, float]],
    rows: list[dict],
    page_height: float = 800,
    page_width: float = 1000,
    pitch: float = 18.5,
    first_row_y: float = 110,
    border_top: float = 68,
    border_bottom: float = 770,
) -> None:
    """rows: список dict с ключами number (str), time (str|None),
    time_mode ('normal'|'merged'|'none'), cells: {group: [ops]}.
    ops: список (dx, dy, text, font, size)."""
    pb = PageBuilder(path, page_width, page_height, week_text)
    # Заголовки групп
    for name, cx in group_centers:
        pb.centered(cx, 80, name, "KtiSans-Bold", 9)
    centers = [cx for _, cx in group_centers]
    borders = []
    for i, cx in enumerate(centers):
        if i == 0:
            borders.append(cx - (centers[1] - cx) / 2.0)
        else:
            borders.append((centers[i - 1] + cx) / 2.0)
    borders.append(centers[-1] + (centers[-1] - centers[-2]) / 2.0)
    for bx in borders:
        pb.line(bx, border_top, border_bottom)
    # Строки
    for r_i, row in enumerate(rows):
        y = first_row_y + r_i * pitch
        mode = row.get("time_mode", "normal")
        if mode == "merged":
            # Слитая строка вида «515.20-16.45»: номер 5 + время 15.20–16.45
            pb.text(60, y, f"{row['number']}{row['time']}", "KtiSans", 8.6)
        else:
            pb.text(60, y, str(row["number"]), "KtiSans", 8.2)
            if mode == "normal" and row.get("time"):
                pb.text(82, y, row["time"], "KtiSans", 6.4)
        cells = row.get("cells") or {}
        for g_index, (gname, _cx) in enumerate(group_centers):
            ops = cells.get(gname)
            if not ops:
                continue
            left = borders[g_index]
            for dx, dy, text, font, size in ops:
                pb.text(left + 4 + dx, y + dy, text, font, size)
    pb.save()


def subject_ops(subject: str, room: str | None = None, teacher: str | None = None,
                inline_room: bool = False, extra: list[tuple[float, str, str, float]] | None = None):
    """Обычная ячейка: предмет (крупно), кабинет (мелко, чуть выше), преподаватель."""
    ops = []
    if inline_room and room:
        ops.append((0, 0, f"{subject} {room}", "KtiSans-Bold", 8.6))
    else:
        ops.append((0, 0, subject, "KtiSans-Bold", 8.6))
        if room:
            ops.append((1, -2.2, room, "KtiSans", 5.2))
    if teacher:
        ops.append((1, 5.5, teacher, "KtiSans", 5.2))
    for dy, text, font, size in extra or []:
        ops.append((1, dy, text, "KtiSans", size))
    return ops


def build_main() -> None:
    """36 строк (6 дней × 6 пар), 35 отдельных меток времени + 1 слитая
    «615.20-16.45» (исторический дефект «35 меток времени вместо 36»).
    Есть пустые ячейки, две аудитории «283/278», кириллица, несколько
    преподавателей, пометка «ДЗ», ячейка только с «ЭКЗАМЕН»."""
    groups = [("Т-23", 260), ("Б-12", 420), ("Бух-31", 580), ("Оис-14", 740)]
    days = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота"]
    rows = []
    n = 0
    for d in range(6):
        for lesson in range(1, 7):
            n += 1
            if d == 0 and lesson == 1:
                time, mode = "8.40-10.05", "normal"
            elif d == 0 and lesson == 2:
                time, mode = "10.15-11.40", "normal"
            elif d == 0 and lesson == 3:
                time, mode = "12.00-13.25", "normal"
            else:
                lesson_times = {
                    1: "8.40-10.05", 2: "10.15-11.40", 3: "12.00-13.25",
                    4: "13.35-15.00", 5: "15.20-16.45", 6: "16.50-18.15",
                }
                time, mode = lesson_times[lesson], "normal"
            if d == 5 and lesson == 5:
                # Слитая строка «515.20-16.45»: номер пары 5 и время 15:20–16:45,
                # отдельной метки времени у этой строки нет.
                time, mode = "15.20-16.45", "merged"
            rows.append({"number": str(lesson), "time": time, "time_mode": mode, "cells": {}})

    def row(d, lesson):
        return rows[d * 6 + (lesson - 1)]

    # Понедельник
    row(0, 1)["cells"]["Т-23"] = subject_ops("История", "129", "Шапкина А.А.")
    row(0, 2)["cells"]["Т-23"] = subject_ops("ОАиП", "283/278", "Лобачева Л.Ю., Мещеряков Л.В.")
    row(0, 2)["cells"]["Бух-31"] = subject_ops("Экономика", "102", "Сидорова С.С.", inline_room=True)
    row(0, 3)["cells"]["Оис-14"] = subject_ops(
        "Информатика", "201", "Козлова О.В.", extra=[(8.2, "ДЗ", "KtiSans", 5.2)]
    )
    row(0, 4)["cells"]["Б-12"] = subject_ops("Русский язык", "115", "Неволько А.Ю.")
    # Вторник
    row(1, 1)["cells"]["Б-12"] = subject_ops("Математика", "205", "Петров П.П.")
    row(1, 1)["cells"]["Бух-31"] = subject_ops("ЭКЗАМЕН")
    row(1, 2)["cells"]["Т-23"] = subject_ops("Физика", "310", "Иванов И.И.")
    row(1, 3)["cells"]["Оис-14"] = subject_ops("Базы данных", "404", "Смирнова Е.В.")
    row(1, 2)["cells"]["Оис-14"] = subject_ops("Основы алгоритм.", "401", "Кузнецов А.А.")
    # Среда
    row(2, 1)["cells"]["Б-12"] = subject_ops("Ин.яз.в проф.д.", "212", "Коротаева М.Н.")
    row(2, 2)["cells"]["Б-32"] = subject_ops("Банковское дело", None, "Орлова О.О.")
    row(2, 3)["cells"]["Т-43"] = subject_ops("Веб-разработка", "306", "Махринова Л.А.")
    # Четверг
    row(3, 1)["cells"]["Бух-11"] = subject_ops("Бух.учёт", "108", "Волкова В.В.")
    row(3, 2)["cells"]["Т-13"] = subject_ops("ОАиП", "283", "Лобачева Л.Ю.")
    row(3, 4)["cells"]["Т-33"] = subject_ops("ЭВМ", "272", "Махринова Л.А.")
    # Пятница
    row(4, 1)["cells"]["Оис-24"] = subject_ops("Документ.обесп.", "207", "Егорова Е.Е.")
    row(4, 2)["cells"]["Б-22"] = subject_ops("Финансы", "203", "Николаев Н.Н.")
    row(4, 3)["cells"]["Т-23"] = subject_ops("ДМ с ЭМЛ", "272", "Махринова Л.А.")
    # Суббота: пара 5 — слитый номер+время «515.20-16.45»
    row(5, 1)["cells"]["Т-23"] = subject_ops("Физ-ра", None, "Смирнов С.С.")
    row(5, 5)["cells"]["Т-23"] = subject_ops("Физика", "310", "Иванов И.И.")

    draw_table(
        OUT_DIR / "synthetic_main.pdf",
        week_text="Расписание занятий на неделю 23.12.2024 - 28.12.2024",
        days=days,
        group_centers=groups,
        rows=rows,
    )


def build_unknown_time_and_subgroups() -> None:
    """18 строк (3 пары × 6 дней), большая высота строки: проверяем
    неизвестное время (строка без метки), подгруппы (два блока в ячейке),
    две аудитории и пустые ячейки."""
    groups = [("Т-23", 280), ("Б-12", 470), ("Бух-31", 660)]
    days = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота"]
    rows = []
    for d in range(6):
        for lesson in range(1, 4):
            if d == 4 and lesson == 2:
                rows.append({"number": str(lesson), "time": None, "time_mode": "none", "cells": {}})
            else:
                t = {1: "8.30-9.55", 2: "10.05-11.30", 3: "12.00-13.25"}[lesson]
                rows.append({"number": str(lesson), "time": t, "time_mode": "normal", "cells": {}})

    def row(d, lesson):
        return rows[d * 3 + (lesson - 1)]

    # Ячейка с двумя подгруппами (высота строки 46 pt)
    row(0, 1)["cells"]["Т-23"] = [
        (0, -14, "Подгруппа 1", "KtiSans-Bold", 6.5),
        (0, -5, "Основы права 204", "KtiSans-Bold", 8.6),
        (1, 0, "Иванова И.И.", "KtiSans", 5.2),
        (0, 7, "Подгруппа 2", "KtiSans-Bold", 6.5),
        (0, 15, "Информатика 305", "KtiSans-Bold", 8.6),
        (1, 20, "Козлова О.В.", "KtiSans", 5.2),
    ]
    row(0, 2)["cells"]["Б-12"] = subject_ops("Математика", "205", "Петров П.П.")
    row(0, 3)["cells"]["Бух-31"] = subject_ops("Экономика", "102", "Сидорова С.С.")
    row(1, 1)["cells"]["Т-23"] = subject_ops("История", "129", "Шапкина А.А.")
    row(1, 2)["cells"]["Б-12"] = subject_ops("Русский язык", "115", "Неволько А.Ю.")
    row(2, 1)["cells"]["Т-23"] = subject_ops("Физика", "310/312", "Иванов И.И.")
    row(2, 2)["cells"]["Бух-31"] = subject_ops("Бух.учёт", "108", "Волкова В.В.")
    row(3, 1)["cells"]["Б-12"] = subject_ops("Информатика", "201", "Козлова О.В.")
    row(3, 3)["cells"]["Т-23"] = subject_ops("ОАиП", "283", "Лобачева Л.Ю.")
    # Пятница, пара 2 — без метки времени
    row(4, 2)["cells"]["Т-23"] = subject_ops("Физкультура", None, "Смирнов С.С.")
    row(4, 1)["cells"]["Бух-31"] = subject_ops("Статистика", "110", "Орлова О.О.")
    row(5, 1)["cells"]["Т-23"] = subject_ops("ДМ с ЭМЛ", "272", "Махринова Л.А.")
    row(5, 2)["cells"]["Б-12"] = subject_ops("Литература", "117", "Неволько А.Ю.")
    row(5, 3)["cells"]["Бух-31"] = subject_ops("Налоги", "111", "Сидорова С.С.")

    draw_table(
        OUT_DIR / "synthetic_unknown_time_subgroups.pdf",
        week_text="Расписание занятий на неделю 13.01.2025 - 18.01.2025",
        days=days,
        group_centers=groups,
        rows=rows,
        page_height=960,
        page_width=900,
        pitch=46,
        first_row_y=130,
        border_top=68,
        border_bottom=940,
    )


def build_invalid_dates() -> None:
    """Диапазон дат не понедельник–суббота (вторник–суббота) — должен быть
    отклонён целиком (LayoutError), без частичной публикации."""
    groups = [("Т-23", 260), ("Б-12", 420), ("Бух-31", 580)]
    rows = []
    for d in range(6):
        for lesson in range(1, 4):
            rows.append({
                "number": str(lesson),
                "time": {1: "8.30-9.55", 2: "10.05-11.30", 3: "12.00-13.25"}[lesson],
                "time_mode": "normal",
                "cells": {"Т-23": subject_ops("История", "129", "Шапкина А.А.")},
            })
    draw_table(
        OUT_DIR / "synthetic_invalid_dates.pdf",
        week_text="Расписание занятий на неделю 24.12.2024 - 28.12.2024",
        days=["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота"],
        group_centers=groups,
        rows=rows,
        page_height=960,
        page_width=800,
        pitch=40,
        first_row_y=120,
        border_bottom=940,
    )


def main() -> int:
    register_fonts()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    build_main()
    build_unknown_time_and_subgroups()
    build_invalid_dates()
    (OUT_DIR / "synthetic_page.html").write_text(
        "<!DOCTYPE html><html lang=\"ru\"><head><meta charset=\"utf-8\">"
        "<title>Расписание</title></head><body><h1>Страница вместо PDF</h1></body></html>\n",
        encoding="utf-8",
    )
    print("Готово:", OUT_DIR)
    for p in sorted(OUT_DIR.iterdir()):
        print(f"  {p.name}: {p.stat().st_size} байт")
    return 0


if __name__ == "__main__":
    sys.exit(main())
