#!/usr/bin/env python3
"""Генерация PNG-иконок КТИ Мобайл WEB (192, 512, apple-touch 180, favicon 32)."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "web" / "icons"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
BG = (11, 79, 196)
FG = (255, 255, 255)


def make_icon(size: int, path: Path) -> None:
    scale = 4
    s = size * scale
    img = Image.new("RGB", (s, s), BG)
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(FONT, int(s * 0.36))
    text = "КТИ"
    box = draw.textbbox((0, 0), text, font=font)
    tw, th = box[2] - box[0], box[3] - box[1]
    x = (s - tw) // 2 - box[0]
    y = (s - th) // 2 - box[1] - int(s * 0.02)
    draw.text((x, y), text, font=font, fill=FG)
    # Полоска-«строка расписания» под надписью.
    bar_w = int(s * 0.44)
    bar_h = max(2 * scale, int(s * 0.035))
    bx = (s - bar_w) // 2
    by = y + box[3] + int(s * 0.07)
    draw.rounded_rectangle([bx, by, bx + bar_w, by + bar_h], radius=bar_h // 2, fill=FG)
    img = img.resize((size, size), Image.LANCZOS)
    img.save(path, "PNG", optimize=True)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    make_icon(192, OUT / "icon-192.png")
    make_icon(512, OUT / "icon-512.png")
    make_icon(180, OUT / "apple-touch-icon.png")
    make_icon(32, OUT / "favicon-32.png")
    for name in ("icon-192.png", "icon-512.png", "apple-touch-icon.png", "favicon-32.png"):
        p = OUT / name
        print(f"{p.relative_to(ROOT)}: {p.stat().st_size} байт")


if __name__ == "__main__":
    main()
