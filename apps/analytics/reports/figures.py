"""Статичные рисунки по непересчитанным точкам инструмента, без браузера и внешних ресурсов."""

from __future__ import annotations

import math
import re
from io import BytesIO
from pathlib import Path
from typing import Any

from django.conf import settings
from django.utils.translation import get_language
from PIL import Image, ImageDraw, ImageFont

from apps.exports.renderers.fonts import _find_cyrillic_font
from apps.exports.renderers.palette import document_colours

WIDTH = 1440
LABEL_WIDTH = 540


def _png(image: Image.Image) -> bytes:
    output = BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


def tiles(context: dict[str, Any]) -> bytes:
    """Та же сетка и светлые маркеры, что у карты в инструменте."""
    grid = context["tile_grid"]
    unit = WIDTH / grid["width"]
    size = int(grid["size"] * unit)
    image, draw = _canvas(int(grid["height"] * unit) + 74)
    path = _find_cyrillic_font()
    if path:
        draw.font = ImageFont.truetype(str(path), 21)
    tokens = (Path(settings.BASE_DIR) / "static/css/tokens.css").read_text(encoding="utf-8")
    colours = dict(re.findall(r"(--scale-div-[\w-]+):\s*light-dark\((#[\da-fA-F]{6})", tokens))
    palette = document_colours()
    entries = {r.code: r for r in context["local"]}
    for row in context["tile_rows"]:
        x, y = int(row["tile_px"] * unit), int(row["tile_py"] * unit)
        fill = colours.get(row["colour"], "#" + palette.header)
        ink = "white" if row["colour"].endswith("-3") else "#" + palette.text
        entry = entries.get(row["code"])
        draw.rounded_rectangle((x, y, x + size, y + size), 5, fill=fill)
        label = row["abbreviation"]
        while len(label) > 1 and draw.textlength(label) > size - 2:
            label = label[:-1]
        draw.text((x + size / 2, y + size / 2), label if entry else "—", ink, anchor="mm")
    for i, (code, token) in enumerate(context["quadrant_colours"].items()):
        x = i * WIDTH // 4 + 12
        y = image.height - 36
        draw.rectangle((x, y - 14, x + 28, y + 14), fill=colours[token])
        draw.text(
            (x + 40, y),
            code + " · " + str(context["quadrant_labels"][code]),
            "#" + palette.text,
            anchor="lm",
        )
    return _png(image)


def _canvas(height: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new("RGB", (WIDTH, height), "white")
    draw = ImageDraw.Draw(image)
    path = _find_cyrillic_font()
    draw.font = ImageFont.truetype(str(path), 26) if path else ImageFont.load_default(size=26)
    return image, draw


def _tick(value: float) -> str:
    text = f"{value:.5g}"
    return text if (get_language() or "ru").startswith("en") else text.replace(".", ",")


def _range(low: float, high: float) -> tuple[float, float]:
    return (low - 0.5, high + 0.5) if low == high else (low, high)


def _scaled(value: float, log: bool) -> float:
    return math.log10(value) if log else value


def plot(
    points: list[tuple[float, float]],
    *,
    annual: bool = False,
    breaks: list[int] | None = None,
    diagonal: bool = False,
    logarithmic: str = "",
    axes: bool = False,
) -> bytes:
    """Ряды соединяются только в пределах одного сопоставимого отрезка."""
    image, draw = _canvas(540)
    palette = document_colours()
    line, grid, ink = "#" + palette.bar, "#" + palette.rule, "#" + palette.muted
    left, right, top, bottom = 196, 1340, 32, 472
    log_x = "x" in logarithmic
    log_y = "y" in logarithmic
    data = [
        (_scaled(x, log_x), _scaled(y, log_y))
        for x, y in points
        if (not log_x or x > 0) and (not log_y or y > 0)
    ]
    if not data:
        return b""
    xs, ys = zip(*data, strict=True)
    lo, hi = min(xs), max(xs)
    low, high = min(ys), max(ys)
    lo, low, hi, high = (0, 0, 1, 1) if diagonal else (lo, low, hi, high)
    lo, hi = _range(lo, hi)
    low, high = _range(low, high)

    def px(x: float) -> int:
        return round(left + (right - left) * (x - lo) / (hi - lo))

    def py(y: float) -> int:
        return round(bottom - (bottom - top) * (y - low) / (high - low))

    for i in range(6):
        x, y = lo + (hi - lo) * i / 5, low + (high - low) * i / 5
        draw.line((left, py(y), right, py(y)), grid, width=2)
        draw.text((left - 18, py(y)), _tick(10**y if log_y else y), ink, anchor="rm")
        x = round(x) if annual else x
        if not annual or i == 0 or x > round(lo + (hi - lo) * (i - 1) / 5):
            draw.text((px(x), bottom + 32), _tick(10**x if log_x else x), ink, anchor="mm")
    if axes and low <= 0 <= high:
        draw.line((left, py(0), right, py(0)), ink, width=2)
    if axes and lo <= 0 <= hi:
        draw.line((px(0), top, px(0), bottom), ink, width=2)
    if diagonal:
        draw.line((left, bottom, right, top), ink, width=3)
    for year in (mark for mark in breaks or [] if lo < mark <= hi):
        x = px(year - 0.5)
        for y in range(top, bottom, 18):
            draw.line((x, y, x, y + 8), "#" + palette.series[1], width=3)
    for i, (x, y) in enumerate(data):
        sx, sy = px(x), py(y)
        if i and (diagonal or (annual and x - xs[i - 1] == 1 and x not in (breaks or []))):
            draw.line((px(xs[i - 1]), py(ys[i - 1]), sx, sy), line, width=5)
        if not diagonal:
            draw.ellipse((sx - 8, sy - 8, sx + 8, sy + 8), line, "white", width=1)
    return _png(image)


def bars(values: list[tuple[str, float, str]]) -> bytes:
    """Сохранить порядок и формат подписей, включая отрицательные значения индекса."""
    palette = document_colours()
    image, draw = _canvas(56 * len(values) + 16)
    low = min(0, *[v for _, v, _ in values])
    high = max(0, *[v for _, v, _ in values])
    scale = 660 / (high - low or 1)
    baseline = round(568 - low * scale)
    for row, (name, value, number) in enumerate(values):
        label = name
        y = 36 + row * 56
        end = round(baseline + value * scale)
        if draw.textlength(label) > LABEL_WIDTH:
            label = label[:42]
            while draw.textlength(label + "…") > LABEL_WIDTH:
                label = label[:-1]
            label += "…"
        draw.text((4, y), label, "#" + palette.text, anchor="lm")
        draw.line((568, y, 1228, y), "#" + palette.stripe, width=24)
        draw.line((baseline, y, end, y), "#" + palette.bar, width=24)
        draw.text((WIDTH - 4, y), number, "#" + palette.text, anchor="rm")
    draw.line((baseline, 8, baseline, image.height - 8), "#" + palette.muted, width=2)
    return _png(image)
