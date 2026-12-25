"""Векторная динамика и сопоставление территорий для автономных отчётов."""

from __future__ import annotations

import io
import math
from dataclasses import replace
from typing import Any

from django.utils.translation import gettext
from PIL import Image, ImageDraw, ImageFont
from reportlab.graphics.shapes import Circle, Drawing, Line, Rect, String
from reportlab.lib.colors import HexColor
from reportlab.pdfbase.pdfmetrics import stringWidth

from ..reports.base import ReportDocument, Table, format_value
from .fonts import _find_cyrillic_font, register_report_fonts
from .overview import MAX_LINES, Overview, overview, periods
from .palette import document_colours

WIDTH = 500
HEIGHT = 164
FONT_SIZE = 9
RESOLUTION = 3
TARGET_TICKS = 6


def _short(text: str, width: float) -> str:
    font, _ = register_report_fonts()
    if stringWidth(text, font, FONT_SIZE) <= width:
        return text
    while text and stringWidth(text + "…", font, FONT_SIZE) > width:
        text = text[:-1]
    return text + "…"


def _label(
    plot: Drawing, x: float, y: float, text: str, colour: str, *, anchor: str = "start"
) -> None:
    font, _ = register_report_fonts()
    plot.add(
        String(
            x,
            y,
            text,
            fontName=font,
            fontSize=FONT_SIZE,
            fillColor=HexColor("#" + colour),
            textAnchor=anchor,
        )
    )


def _bars(preview: Overview) -> Drawing:
    palette = document_colours()
    plot = Drawing(WIDTH, 20 * len(preview.rows))
    values = [value for _, value in preview.rows]
    low, high = min(0, *values), max(0, *values)
    scale = 225 / (high - low or 1)
    left = 185
    zero = left - low * scale
    for i, (name, value) in enumerate(preview.rows):
        y = plot.height - i * 20 - 14
        _label(plot, 0, y, _short(name, left - 6), palette.text)
        plot.add(
            Rect(left, y - 1, 225, 9, strokeColor=None, fillColor=HexColor("#" + palette.stripe))
        )
        plot.add(
            Rect(
                zero + min(0, value) * scale,
                y - 1,
                abs(value) * scale,
                9,
                strokeColor=None,
                fillColor=HexColor("#" + palette.bar),
            )
        )
        plot.add(
            Line(
                zero, y - 2, zero, y + 9, strokeColor=HexColor("#" + palette.muted), strokeWidth=0.5
            )
        )
        _label(plot, WIDTH - 2, y, format_value(value, preview.column), palette.text, anchor="end")
    return plot


def _timeline(table: Table) -> Drawing | None:
    columns = periods(table)
    if not 1 <= len(table.rows) <= MAX_LINES or len(columns) < 2:  # noqa: PLR2004
        return None
    years = [int(c.key) for c in columns]
    if years != sorted(set(years)):
        return None
    values = [
        float(row[c.key]) for row in table.rows for c in columns if row.get(c.key) is not None
    ]
    if not values:
        return None
    palette = document_colours()
    plot = Drawing(WIDTH, HEIGHT + 16 * len(table.rows))
    low, high = min(values), max(values)
    if high == low:
        offset = max(abs(high) * 0.05, 1)
        low, high = low - offset, high + offset
    left, right = 75, WIDTH - 15
    step = (right - left) / (years[-1] - years[0])
    tick = math.ceil((years[-1] - years[0]) / TARGET_TICKS)
    decimals = max(columns[0].decimals, 1 - math.floor(math.log10(high - low)))
    for i in range(5):
        val = low + (high - low) * i / 4
        y = 24 + 30 * i
        plot.add(Line(left, y, right, y, strokeColor=HexColor("#" + palette.rule), strokeWidth=0.5))
        _label(
            plot,
            left - 6,
            y - 3,
            format_value(val, replace(columns[0], decimals=decimals)),
            palette.muted,
            anchor="end",
        )
    for year in range(years[0], years[-1] + 1):
        x = left + (year - years[0]) * step
        if year in table.breaks and year > years[0]:
            pos = x - step / 2
            plot.add(
                Line(
                    pos,
                    24,
                    pos,
                    144,
                    strokeColor=HexColor("#" + palette.muted),
                    strokeDashArray=[2, 3],
                    strokeWidth=0.7,
                )
            )
        if year == years[-1] or ((year - years[0]) % tick == 0 and years[-1] - year >= tick / 2):
            _label(plot, x, 7, str(year), palette.muted, anchor="middle")
    for i, row in enumerate(table.rows):
        colour = palette.series[i]
        plot.add(
            Circle(
                left,
                HEIGHT + 16 * (len(table.rows) - i - 1) + 3,
                3,
                strokeColor=None,
                fillColor=HexColor("#" + colour),
            )
        )
        _label(
            plot,
            left + 10,
            HEIGHT + 16 * (len(table.rows) - i - 1),
            _short(str(row["territory"]), WIDTH - left - 10),
            colour,
        )
        previous = None
        for year in years:
            value = row.get(str(year))
            if value is None:
                previous = None
                continue
            x = left + (year - years[0]) * step
            y = 24 + 120 * (value - low) / (high - low)
            if previous and previous[0] == year - 1 and year not in table.breaks_for(i):
                plot.add(
                    Line(
                        previous[1],
                        previous[2],
                        x,
                        y,
                        strokeColor=HexColor("#" + colour),
                        strokeWidth=1.6,
                    )
                )
            plot.add(Circle(x, y, 2, strokeColor=None, fillColor=HexColor("#" + colour)))
            previous = (year, x, y)
    return plot


def positions(document: ReportDocument) -> tuple[str, Drawing] | None:
    """Первый доступный показатель каждой темы, с явным знаменателем и годом."""
    if "territory" not in document.calculation:
        return None
    samples: dict[str, dict[str, Any]] = {}
    for table in document.tables:
        if not {"title", "theme", "rank", "of", "year"}.issubset(c.key for c in table.columns):
            continue
        for row in table.rows:
            if (
                row.get("theme")
                and row.get("rank")
                and row.get("of")
                and 1 <= row["rank"] <= row["of"]
            ):
                samples.setdefault(row["theme"], row)
    if not samples:
        return None
    subset = list(samples.values())[:6]
    palette = document_colours()
    plot = Drawing(WIDTH, 21 * len(subset))
    first, last = 265, 430
    for i, row in enumerate(subset):
        y = plot.height - 21 * i - 14
        label = f"{row['title']} · {row['year']}"
        _label(plot, 0, y, _short(label, first - 8), palette.text)
        plot.add(
            Line(first, y + 3, last, y + 3, strokeColor=HexColor("#" + palette.rule), strokeWidth=1)
        )
        x = first + (row["rank"] - 1) / max(1, row["of"] - 1) * (last - first)
        plot.add(Circle(x, y + 3, 3.8, strokeColor=None, fillColor=HexColor("#" + palette.bar)))
        _label(plot, WIDTH - 2, y, f"{row['rank']} / {row['of']}", palette.text, anchor="end")
    return gettext("Места по разным темам · от первого слева до последнего справа"), plot


def figure(document: ReportDocument) -> tuple[str, Drawing] | None:
    """Рисунок по первому набору без повторения уже приложенной карты или диаграммы."""
    if not document.tables or any(section.images for section in document.sections):
        return None
    if profile := positions(document):
        return profile
    if timeline := _timeline(document.tables[0]):
        unit = dict(document.meta).get(gettext("Единица измерения"))
        title = gettext("Динамика по годам")
        return " · ".join(filter(None, (title, unit))), timeline
    if preview := overview(document):
        return preview.heading, _bars(preview)
    return None


def png(plot: Drawing) -> bytes:
    """Выгрузить тот же рисунок в высоком разрешении для Word и автономной страницы."""
    scale = RESOLUTION
    width, height = plot.width * scale, plot.height * scale
    image = Image.new("RGB", (width, height), "#" + document_colours().paper)
    painter = ImageDraw.Draw(image)
    path = _find_cyrillic_font()
    font = (
        ImageFont.truetype(str(path), FONT_SIZE * scale)
        if path
        else ImageFont.load_default(size=FONT_SIZE * scale)
    )
    for shape in plot.contents:
        paint = shape.strokeColor if isinstance(shape, Line) else shape.fillColor
        colour = tuple(round(255 * component) for component in paint.rgb())
        if isinstance(shape, Line):
            points = (
                shape.x1 * scale,
                height - shape.y1 * scale,
                shape.x2 * scale,
                height - shape.y2 * scale,
            )
            if shape.strokeDashArray:
                for y in range(int(points[3]), int(points[1]), 5 * scale):
                    painter.line((points[0], y, points[0], y + 2 * scale), colour, 2)
            else:
                painter.line(points, colour, max(1, round(shape.strokeWidth * scale)))
        elif isinstance(shape, String):
            anchor = {"start": "ls", "middle": "ms", "end": "rs"}[shape.textAnchor]
            painter.text(
                (shape.x * scale, height - shape.y * scale),
                shape.text,
                fill=colour,
                font=font,
                anchor=anchor,
            )
        elif isinstance(shape, Circle):
            x, y, r = shape.cx * scale, height - shape.cy * scale, shape.r * scale
            painter.ellipse((x - r, y - r, x + r, y + r), fill=colour)
        elif isinstance(shape, Rect) and shape.width:
            x, y = shape.x * scale, height - shape.y * scale
            painter.rectangle(
                (x, y - shape.height * scale, x + shape.width * scale, y), fill=colour
            )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()
