"""Автономный отчёт с выбором периода, поиском и сравнением значений."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from django.conf import settings
from django.template.loader import render_to_string
from django.utils.translation import gettext

from ..reports.base import COLUMN_NUMBER, ReportDocument, Table, format_value


def _view(table: Table, unit: str) -> dict[str, Any]:
    """Подготовить строки и столбцы, которые можно сравнивать в общей единице."""
    keys = [col.key for col in table.columns]
    profile = "of" in keys and "rank" in keys
    label = "title" if profile else "region" if "region" in keys else "territory"
    # При прокрутке закреплено название региона или показателя.
    columns = sorted(table.columns, key=lambda col: col.key != label)
    keys = [col.key for col in columns]
    measures = [
        col
        for col in table.columns
        if col.is_numeric
        and col.key not in {"of", "year", "ratio", "change"}
        and (col.key == "rank" if profile else col.key != "rank")
    ]
    places = profile or bool(measures and measures[0].key.startswith("y"))
    if places:
        unit = gettext("Место в рейтинге")
    elif table.rows and "unit" in keys:
        unit = table.rows[0].get("unit", "")
    data = []
    for row in table.rows:
        data.append(
            {
                "label": row.get(label, ""),
                "values": [row.get(col.key) for col in measures],
                "cells": [
                    str(row[col.key])
                    if (col.key == "year" or col.kind == COLUMN_NUMBER)
                    and row.get(col.key) is not None
                    else format_value(row.get(col.key), col)
                    for col in columns
                ],
            }
        )
    return {
        "title": table.title,
        "note": table.note,
        "unit": unit,
        "profile": places,
        "measureIndexes": [keys.index(col.key) for col in measures],
        "columns": [col.title for col in columns],
        "numeric": [col.is_numeric for col in columns],
        "periods": [col.title for col in measures],
        "initialPeriod": table.initial_period,
        "data": data,
    }


def render(document: ReportDocument) -> bytes:
    """Вложить стили, сценарий и экранированные значения без сетевых зависимостей."""
    root = Path(settings.BASE_DIR) / "static"
    unit = next(
        (
            value
            for name, value in document.meta
            if name in {"Единица измерения", gettext("Единица измерения")}
        ),
        "",
    )
    sections = [
        {
            "heading": section.heading,
            "paragraphs": section.paragraphs,
            "tables": [_view(table, unit) for table in section.tables],
        }
        for section in document.sections
    ]
    return render_to_string(
        "exports/interactive.html",
        {
            "report": document,
            "sections": sections,
            "styles": (root / "css/tokens.css").read_text(encoding="utf-8")
            + (root / "css/report.css").read_text(encoding="utf-8"),
            "script": (root / "js/report.js").read_text(encoding="utf-8"),
        },
    ).encode("utf-8")
