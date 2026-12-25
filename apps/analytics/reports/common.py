"""Общие колонки и разделы расчётов."""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

from django.utils.translation import gettext as _

from apps.core.citation import series_source
from apps.exports.reports.base import (
    COLUMN_INTEGER,
    COLUMN_NUMBER,
    COLUMN_PERCENT,
    Column,
    Section,
    Table,
    format_value,
)

from ..selectors import region_rows

type Context = dict[str, Any]


def text(key: str, title: str, width: int = 30) -> Column:
    return Column(key, title, width=width)


def number(key: str, title: str, digits: int = 4) -> Column:
    return Column(key, title, COLUMN_NUMBER, decimals=digits)


def integer(key: str, title: str) -> Column:
    return Column(key, title, COLUMN_INTEGER, width=12)


def share(key: str, title: str) -> Column:
    return Column(key, title, COLUMN_PERCENT, width=14)


def value(v: Any, digits: int = 3) -> str:
    return format_value(v, number("", "", digits))


def year() -> Column:
    return integer("year", _("Год"))


def region() -> Column:
    return text("name", _("Субъект"), 36)


def table(title: str, columns: list[Column], rows: Iterable[Any], note: str = "") -> Table:
    """Выводить только явно указанные поля. Служебные ключи и объекты не передавать."""
    result = Table(columns, [], title=title, note=note)
    for row in rows:
        record = {}
        for col in columns:
            v = row.get(col.key) if isinstance(row, dict) else getattr(row, col.key)
            if v is not None:
                if not col.is_numeric:
                    v = str(v)
                elif not math.isfinite(v):
                    v = None
            record[col.key] = v
        result.rows.append(record)
    return result


def figure(section: Section, image: bytes, caption: str) -> None:
    if image:
        section.images.append(image)
        section.captions.append(caption)


def regression(section: Section, fit: Any) -> None:
    if not fit:
        return
    section.tables.extend(
        [
            table(
                _("Регрессия"),
                [
                    integer("observations", _("Наблюдения")),
                    number("r_squared", "R²"),
                    number("adjusted_r_squared", _("Скорректированный R²")),
                    number("f_value", "F"),
                    number("f_p_value", "p (F)", 6),
                ],
                [fit],
            ),
            table(
                _("Коэффициенты регрессии"),
                [
                    text("name", _("Параметр"), 38),
                    number("value", _("Оценка"), 8),
                    number("std_error", _("Стандартная ошибка"), 8),
                    number("t_value", "t"),
                    number("p_value", "p", 6),
                ],
                fit.coefficients,
                _("Робастные стандартные ошибки.") if fit.robust else "",
            ),
        ]
    )


def inputs(ctx: Context) -> Section:
    """Таблица используемых рядов и исходных значений в порядке территорий расчёта."""
    columns = ctx["columns"]
    section = Section(_("Исходные данные"))
    section.tables.append(
        table(
            _("Показатели"),
            [
                text("id", "№", 8),
                text("label", _("Показатель"), 44),
                year(),
                text("unit", _("Единица измерения"), 18),
                integer("covered", _("Субъекты")),
                text("source", _("Источник данных"), 32),
            ],
            (
                dict(c, id=f"P{i + 1}", source=series_source(c["key"]))
                for i, c in enumerate(columns)
            ),
        )
    )
    rows = region_rows()
    for start in range(0, len(columns), 5):
        keys = [f"P{i + 1}" for i in range(start, min(start + 5, len(columns)))]
        section.tables.append(
            table(
                _("Значения по регионам"),
                [region(), *[number(k, k) for k in keys]],
                (
                    {
                        "name": r["name"],
                        **{key: columns[start + j]["values"][i] for j, key in enumerate(keys)},
                    }
                    for i, r in enumerate(rows)
                ),
            )
        )
    return section
