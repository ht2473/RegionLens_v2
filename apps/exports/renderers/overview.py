"""Сравнение регионов по одному показателю на первой странице отчёта."""

from __future__ import annotations

import math
from dataclasses import dataclass

from django.utils.translation import gettext

from ..reports.base import COLUMN_NUMBER, Column, ReportDocument

PREVIEW_ROWS = 5


@dataclass(frozen=True)
class Overview:
    heading: str
    column: Column
    rows: list[tuple[str, float]]


def overview(document: ReportDocument) -> Overview | None:
    """Для рейтинга сохраняем его порядок, для ряда берём выбранный период."""
    if not document.tables:
        return None
    table = document.tables[0]
    columns = {column.key: column for column in table.columns}
    if "territory" not in columns:
        return None
    meta = dict(document.meta)
    if "rank" in columns and "value" in columns:
        column = columns["value"]
        heading = gettext("Первые позиции рейтинга")
        period = meta.get(gettext("Год"))
    else:
        periods = [c for c in table.columns if c.kind == COLUMN_NUMBER and c.key[:4].isdigit()]
        if not periods:
            return None
        column = next((c for c in periods if c.key == table.initial_period), periods[-1])
        heading = gettext("Наибольшие значения")
        period = column.title
    rows = [
        (str(row["territory"]), float(value))
        for row in table.rows
        if (value := row.get(column.key)) is not None and math.isfinite(float(value))
    ]
    if len(rows) <= 1:
        return None
    if column.key != "value":
        rows.sort(key=lambda pair: pair[1], reverse=True)
    label = " · ".join(filter(None, (heading, period, meta.get(gettext("Единица измерения")))))
    return Overview(label, column, rows[:PREVIEW_ROWS])
