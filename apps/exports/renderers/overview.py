"""Сравнение регионов по одному показателю на первой странице отчёта."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from django.utils.translation import gettext

from ..reports.base import COLUMN_NUMBER, Column, ReportDocument, Table, format_value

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


MAX_LINES = 3


def periods(table: Table) -> list[Column]:
    """Ряды одной единицы с годами в столбцах, пригодные для общего графика."""
    if not table.columns or table.columns[0].key != "territory":
        return []
    years = table.columns[1:]
    if not years or not all(c.kind == COLUMN_NUMBER and c.key.isdecimal() for c in years):
        return []
    return years


def transpose(table: Table) -> Table:
    """Сравнение нескольких территорий удобнее читать по годам сверху вниз."""
    years = periods(table)
    if not years or not 1 <= len(table.rows) <= MAX_LINES:
        return table
    columns = [Column("year", gettext("Год"), width=10)]
    columns.extend(
        replace(years[0], key=str(i), title=str(row["territory"]), width=24)
        for i, row in enumerate(table.rows)
    )
    rows = [
        {"year": year.title, **{str(i): row.get(year.key) for i, row in enumerate(table.rows)}}
        for year in years
    ]
    return replace(table, columns=columns, rows=rows)


def summary(document: ReportDocument) -> str:
    """Факт из выбранного среза с той же точностью, что и в таблице."""
    if document.summary:
        return document.summary
    if not (preview := overview(document)):
        return ""
    unit = dict(document.meta).get(gettext("Единица измерения"), "")
    table = document.tables[0]
    if preview.column.key == "value":
        name, value = preview.rows[0]
        return gettext(
            "В начале списка — %(name)s (%(value)s). Регионов в выборке — %(count)s."
        ) % {"name": name, "value": format_value(value, preview.column), "count": len(table.rows)}
    if len(table.rows) > MAX_LINES or not periods(table):
        return ""
    return (
        " · ".join(filter(None, (preview.column.title, unit)))
        + ". "
        + ", ".join(
            f"{row['territory']} — {format_value(row.get(preview.column.key), preview.column)}"
            for row in table.rows
        )
        + "."
    )


def _brief_table(table: Table, paragraphs: list[str]) -> Table:
    """Сохранить отбор пользователя в окне из пяти лет, в том числе при развороте."""
    reduced = replace(
        table, rows=table.rows[:PREVIEW_ROWS], row_breaks=table.row_breaks[:PREVIEW_ROWS]
    )
    years = periods(table)
    if len(years) <= PREVIEW_ROWS:
        return reduced
    target = next((i for i, c in enumerate(years) if c.key == table.initial_period), len(years) - 1)
    start = max(0, min(target - PREVIEW_ROWS // 2, len(years) - PREVIEW_ROWS))
    columns = [table.columns[0], *years[start : start + PREVIEW_ROWS]]
    paragraphs.append(
        gettext(
            "Краткая версия таблицы охватывает %(first)s–%(last)s годы. "
            "Полный период доступен в основном отчёте."
        )
        % {"first": columns[1].title, "last": columns[-1].title}
    )
    return replace(
        reduced,
        columns=columns,
        rows=[{c.key: row.get(c.key) for c in columns} for row in reduced.rows],
    )


def publication(document: ReportDocument) -> ReportDocument:
    """Сокращённая копия без скрытой передачи полных таблиц в автономном файле."""
    if not document.brief:
        return document
    sections = []
    for section in document.sections:
        tables = section.tables
        paragraphs = list(section.paragraphs)
        if tables:
            first = tables[0]
            if len(tables) > 1 or len(first.rows) > PREVIEW_ROWS:
                paragraphs.append(
                    gettext(
                        "Краткая версия. Показаны первые строки основной таблицы (%(shown)s из "
                        "%(total)s). Остальные данные доступны в полном отчёте."
                    )
                    % {"shown": min(len(first.rows), PREVIEW_ROWS), "total": len(first.rows)}
                )
            paragraphs.extend(t.note for t in tables[1:] if t.note)
            tables = [_brief_table(first, paragraphs)]
        sections.append(replace(section, tables=tables, paragraphs=paragraphs))
    return replace(document, sections=sections, summary=summary(document))
