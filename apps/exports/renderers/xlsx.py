"""Вывод отчёта в Excel: числа — числами с форматом ячейки, реквизиты — на первом листе."""

from __future__ import annotations

import io
import re
from textwrap import wrap

from django.utils.translation import gettext
from openpyxl import Workbook
from openpyxl.formatting.rule import DataBarRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter, quote_sheetname
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.worksheet.worksheet import Worksheet

from ..reports.base import (
    COLUMN_INTEGER,
    COLUMN_NUMBER,
    COLUMN_PERCENT,
    Column,
    ReportDocument,
    Table,
)
from .overview import overview
from .palette import document_colours
from .safety import safe_cell

# Форматы чисел по видам столбцов.
NUMBER_FORMATS = {
    COLUMN_INTEGER: "#,##0",
    COLUMN_PERCENT: "0.0 %",
}

# Ограничение Excel на длину имени листа.
SHEET_NAME_LIMIT = 31

# Ширина первого столбца листа реквизитов.
META_LABEL_WIDTH = 28
META_VALUE_WIDTH = 80


def render(document: ReportDocument) -> bytes:
    """Собрать книгу Excel по отчёту."""
    workbook = Workbook()
    workbook.properties.creator = "RegionLens"
    workbook.properties.title = document.title
    workbook.properties.description = document.footer
    workbook.remove(workbook.active)

    _write_summary_sheet(workbook, document)

    used_names = set(workbook.sheetnames)
    for index, table in enumerate(document.tables, start=1):
        name = _unique_sheet_name(
            table.title or gettext("Таблица %(index)s") % {"index": index}, used_names
        )
        used_names.add(name)
        _write_table_sheet(workbook.create_sheet(name), table)

    summary = workbook.worksheets[0]
    row = summary.max_row + 2
    for target, source in zip(workbook.worksheets[1:], document.tables, strict=True):
        _banner(summary, row, source.title or target.title, META_LABEL_WIDTH + META_VALUE_WIDTH)
        cell = summary.cell(row, 1)
        cell.hyperlink = Hyperlink(
            ref=cell.coordinate, location=f"{quote_sheetname(target.title)}!A1"
        )
        cell.font = Font(color=document_colours().bar, underline="single", bold=True)
        row += 1

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _height(text: str, width: int) -> int:
    lines = sum(
        max(1, len(wrap(line, width=max(1, int(width * 0.78))))) for line in text.splitlines()
    )
    return min(408, 10 + 16 * max(1, lines))


def _banner(sheet: Worksheet, row: int, text: str, width: int, columns: int = 2) -> None:
    palette = document_colours()
    if columns > 1:
        sheet.merge_cells(start_row=row, end_row=row, start_column=1, end_column=columns)
    cell = sheet.cell(row, 1, safe_cell(text))
    cell.alignment = Alignment(vertical="center", wrap_text=True, indent=1, horizontal="left")
    cell.font = Font(color=palette.header_text, bold=True)
    cell.fill = PatternFill("solid", fgColor=palette.header)
    sheet.row_dimensions[row].height = _height(text, width)


def _page_setup(sheet: Worksheet) -> None:
    sheet.sheet_view.showGridLines = False
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0


def _write_summary_sheet(workbook: Workbook, document: ReportDocument) -> None:
    """Записать лист с названием отчёта и его реквизитами."""
    palette = document_colours()
    sheet = workbook.create_sheet(gettext("Отчёт"))
    _page_setup(sheet)
    sheet.page_setup.fitToHeight = 1
    sheet.column_dimensions["A"].width = META_LABEL_WIDTH
    sheet.column_dimensions["B"].width = META_VALUE_WIDTH
    width = META_LABEL_WIDTH + META_VALUE_WIDTH
    _banner(sheet, 1, document.title, width * 2 // 3)
    sheet["A1"].font = Font(bold=True, size=14, color=palette.text)
    sheet.row_dimensions[1].height *= 1.4
    _banner(sheet, 2, document.subtitle, width)
    sheet["A2"].font = Font(color=palette.muted)

    row = 4
    if preview := overview(document):
        _banner(sheet, row, preview.heading, width)
        row += 1
        start = row
        for label, value in preview.rows:
            sheet.cell(row, 1, safe_cell(label)).alignment = Alignment(
                vertical="center", wrap_text=True
            )
            cell = sheet.cell(row, 2, value)
            cell.number_format = _number_format(preview.column)
            cell.alignment = Alignment(vertical="center", horizontal="right", indent=1)
            sheet.row_dimensions[row].height = _height(label, META_LABEL_WIDTH)
            row += 1
        values = [value for _, value in preview.rows]
        sheet.conditional_formatting.add(
            f"B{start}:B{row - 1}",
            DataBarRule(
                start_type="num",
                start_value=min(0, *values),
                end_type="num",
                end_value=max(0, *values) if any(values) else 1,
                color=palette.bar,
                minLength=0,
                maxLength=80,
            ),
        )
        row += 1

    for label, text in document.meta:
        for index, content in enumerate((label, text), start=1):
            cell = sheet.cell(row, index, safe_cell(content))
            cell.font = Font(bold=index == 1, color=palette.text)
            cell.alignment = Alignment(
                horizontal="left", vertical="center", wrap_text=True, indent=1
            )
            if row % 2:
                cell.fill = PatternFill("solid", fgColor=palette.stripe)
        sheet.row_dimensions[row].height = max(
            _height(label, META_LABEL_WIDTH), _height(text, META_VALUE_WIDTH)
        )
        row += 1
    if document.footer:
        _banner(sheet, row + 1, document.footer, width)


def _number_format(column: Column) -> str:
    if column.key == "year":
        return "0"
    if column.kind == COLUMN_NUMBER:
        return "#,##0" + ("." + "0" * column.decimals if column.decimals else "")
    return NUMBER_FORMATS.get(column.kind, "General")


def _write_table_sheet(sheet: Worksheet, table: Table) -> None:
    """Записать одну таблицу отчёта на лист; шапка — как у таблиц сайта."""
    palette = document_colours()
    rule = Side(style="thin", color=palette.rule)
    border = Border(left=rule, right=rule, top=rule, bottom=rule)
    header_border = Border(
        left=rule, right=rule, top=rule, bottom=Side(style="medium", color=palette.header_rule)
    )
    header_fill = PatternFill("solid", fgColor=palette.header)
    header_font = Font(bold=True, size=11, color=palette.header_text)

    _page_setup(sheet)
    sheet.page_setup.orientation = sheet.ORIENTATION_LANDSCAPE
    widths = [max(col.width, 16 if col.kind == COLUMN_NUMBER else 11) for col in table.columns]
    sheet.page_setup.fitToWidth = max(1, (sum(widths) + 149) // 150)
    sheet.print_title_cols = "A:A"
    header_row = 1
    if table.note:
        _banner(sheet, 1, table.note, min(sum(widths), 108), len(widths))
        header_row = 3

    sheet.print_title_rows = f"{header_row}:{header_row}"
    sheet.row_dimensions[header_row].height = max(
        _height(col.title, width - 3) for col, width in zip(table.columns, widths, strict=True)
    )
    for index, column in enumerate(table.columns, start=1):
        cell = sheet.cell(row=header_row, column=index, value=safe_cell(column.title))
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(
            horizontal="right" if column.is_numeric else "left",
            vertical="center",
            wrap_text=True,
            indent=1,
        )
        cell.border = header_border
        sheet.column_dimensions[get_column_letter(index)].width = widths[index - 1]

    stripe = PatternFill("solid", fgColor=palette.stripe)
    for offset, row in enumerate(table.rows, start=header_row + 1):
        height = 24
        for index, column in enumerate(table.columns, start=1):
            cell = sheet.cell(row=offset, column=index, value=safe_cell(row.get(column.key)))
            cell.border = border
            if (offset - header_row) % 2 == 0:
                cell.fill = stripe
            if column.is_numeric:
                cell.number_format = _number_format(column)
                cell.alignment = Alignment(
                    horizontal="right", vertical="center", shrink_to_fit=True, indent=1
                )
            else:
                height = max(height, _height(str(cell.value or ""), widths[index - 1]))
                cell.alignment = Alignment(
                    horizontal="left", vertical="center", wrap_text=True, indent=1
                )
        sheet.row_dimensions[offset].height = height

    sheet.freeze_panes = sheet.cell(row=header_row + 1, column=2)
    sheet.auto_filter.ref = (
        f"A{header_row}:{get_column_letter(len(table.columns))}{header_row + len(table.rows)}"
    )


def _unique_sheet_name(title: str, used: set[str]) -> str:
    """Привести название таблицы к допустимому и неповторяющемуся имени листа (до 31 знака)."""
    cleaned = re.sub(r"[\\/*?:\[\]]", " ", title).strip(" '") or gettext("Таблица")
    name = cleaned[:SHEET_NAME_LIMIT].rstrip(" '")
    if len(cleaned) > SHEET_NAME_LIMIT:
        name = name.rsplit(" ", 1)[0] or name

    suffix = 2
    while name.casefold() in {item.casefold() for item in used}:
        tail = f" ({suffix})"
        name = cleaned[: SHEET_NAME_LIMIT - len(tail)].rstrip() + tail
        suffix += 1
    return name
