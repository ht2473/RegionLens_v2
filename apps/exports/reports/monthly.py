"""Помесячная диаграмма из того же ряда России, что открыт на странице показателя."""

from __future__ import annotations

import math
from typing import Any

from django.utils.translation import gettext as _
from reportlab.graphics.shapes import Circle, Drawing, Line
from reportlab.lib.colors import HexColor

from apps.catalog.monthly import CHART_YEARS, MONTHS_SHORT, MonthlySpec, _chart_note
from apps.warehouse.queries import COUNTRY_CODE
from apps.warehouse.queries.monthly import month_timeline

from ..renderers.figures import WIDTH, _label, png
from ..renderers.palette import document_colours
from .base import COLUMN_NUMBER, Column, Section, Table, format_value


def monthly_section(spec: MonthlySpec, table: Table) -> Section:
    """Итог из источника не складываем из строк субъектов, пропуски не заполняем."""
    note = _chart_note(spec)
    if spec.style == "ytd_index":
        note = _("Индекс за период с начала года к тому же периоду предыдущего года. База — 100.")
    if spec.style == "yoy":
        note = _("Индекс к тому же месяцу предыдущего года. База — 100.")
    table.note = note
    section = Section(tables=[table])
    observations = month_timeline(spec.key, COUNTRY_CODE, spec.chart_kind)
    if not observations:
        return section
    labels, lines = _series(spec, observations)
    values = [v for line in lines.values() for v in line if v is not None]
    if values:
        section.images.append(_diagram(labels, lines, min(values), max(values), spec.precision))
        section.captions.append(_("Россия по месяцам") + " · " + spec.chart_unit)
    return section


def _series(
    spec: MonthlySpec, observations: list[dict[str, Any]]
) -> tuple[list[str], dict[str, list[float | None]]]:
    """Даты на начало месяца идут непрерывно, остальные ряды наложены по годам."""
    values = {(int(r["year"]), int(r["month"])): r["value"] for r in observations}
    if spec.style == "month_start":
        indexed = {y * 12 + m - 1: v for (y, m), v in values.items()}
        span = range(min(indexed), max(indexed) + 1)
        return [f"{i // 12}-{i % 12 + 1:02d}" for i in span], {
            _("Россия"): [indexed.get(i) for i in span]
        }
    years = sorted({y for y, _m in values})[-CHART_YEARS:]
    return [str(m) for m in MONTHS_SHORT], {
        str(y): [values.get((y, m)) for m in range(1, 13)] for y in reversed(years)
    }


def _diagram(
    labels: list[str], lines: dict[str, list[float | None]], low: float, high: float, digits: int
) -> bytes:
    colours = document_colours()
    plot = Drawing(WIDTH, 188)
    if low == high:
        offset = max(abs(low) * 0.05, 1)
        low, high = low - offset, high + offset
    axis = Column(
        "value", "", COLUMN_NUMBER, decimals=max(digits, 1 - math.floor(math.log10(high - low)))
    )
    left, right = 84, WIDTH - 22
    step = (right - left) / max(1, len(labels) - 1)
    for i in range(5):
        val = low + (high - low) * i / 4
        y = 24.0 + 30 * i
        plot.add(Line(left, y, right, y, strokeColor=HexColor("#" + colours.rule), strokeWidth=0.5))
        _label(plot, left - 6, y - 3, format_value(val, axis), colours.muted, anchor="end")
    interval = (
        math.ceil(len(labels) / len(MONTHS_SHORT)) if len(lines) > 1 else math.ceil(len(labels) / 6)
    )
    for i, label in enumerate(labels):
        if i == len(labels) - 1 or (i % interval == 0 and len(labels) - 1 - i >= interval / 2):
            _label(plot, left + i * step, 7, label, colours.muted, anchor="middle")
    for pos, (name, series) in reversed(list(enumerate(lines.items()))):
        colour = colours.series[pos]
        ink = HexColor("#" + colour)
        plot.add(Circle(left + pos * 118, 169, 3, strokeColor=None, fillColor=ink))
        _label(plot, left + pos * 118 + 9, 166, name, colour)
        last = None
        for i, v in enumerate(series):
            if v is None:
                last = None
                continue
            x = left + i * step
            y = 24 + 120 * (v - low) / (high - low)
            if last:
                plot.add(Line(*last, x, y, strokeColor=ink, strokeWidth=1.6 if pos == 0 else 1))
            plot.add(Circle(x, y, 2, strokeColor=None, fillColor=ink))
            last = (x, y)
    return png(plot)
