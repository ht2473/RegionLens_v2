"""Вывод отчёта в Excel: числа — числами с форматом ячейки, реквизиты — на первом листе."""

from __future__ import annotations

import io
import math
import re
from textwrap import wrap

from django.utils.translation import gettext
from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.chart.legend import LegendEntry
from openpyxl.drawing.image import Image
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
from .figures import png, positions
from .overview import MAX_LINES, overview, periods
from .overview import summary as lead_text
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

    _illustrate(workbook, document, row + 1)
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


CHART_WIDTH = 18
CHART_HEIGHT = 9
IMAGE_WIDTH = 675
IMAGE_HEIGHT = 410


def _illustrate(book: Workbook, document: ReportDocument, start: int) -> None:
    """Сводка с диаграммой Excel и подписями. Листы данных остаются прямоугольными."""
    sheet = book.worksheets[0]
    row = start
    width = META_LABEL_WIDTH + META_VALUE_WIDTH
    if text := lead_text(document):
        _banner(sheet, row, text, width)
        row += 2
    if document.tables and not any(s.images for s in document.sections):
        chart = _chart(book, document)
        if chart is not None:
            chart.width = CHART_WIDTH
            chart.height = CHART_HEIGHT
            sheet.add_chart(chart, f"A{row}")
            row += 20
        elif profile := positions(document):
            caption, drawing = profile
            _banner(sheet, row, caption, width)
            image = Image(io.BytesIO(png(drawing)))
            image.height = round(IMAGE_WIDTH * image.height / image.width)
            image.width = IMAGE_WIDTH
            sheet.add_image(image, f"A{row + 1}")
            row += math.ceil(image.height / 20) + 3
    for section in document.sections:
        if section.heading and (section.paragraphs or section.images):
            _banner(sheet, row, section.heading, width)
            row += 1
        for paragraph in section.paragraphs:
            _banner(sheet, row, paragraph, width)
            sheet.cell(row, 1).font = Font(color=document_colours().text)
            sheet.cell(row, 1).fill = PatternFill()
            row += 1
        for picture, caption in section.figures():
            if caption and caption != section.heading:
                _banner(sheet, row, caption, width)
                row += 1
            image = Image(io.BytesIO(picture))
            scale = min(IMAGE_WIDTH / image.width, IMAGE_HEIGHT / image.height, 1)
            image.width, image.height = round(image.width * scale), round(image.height * scale)
            sheet.add_image(image, f"A{row}")
            row += math.ceil(image.height / 20) + 2


def _chart(book: Workbook, document: ReportDocument) -> LineChart | BarChart | None:
    table = document.tables[0]
    source = book.worksheets[1]
    header = 3 if table.note else 1
    years = periods(table)
    if 1 <= len(table.rows) <= MAX_LINES and len(years) > 1:
        return _trend(book, table, source, header)
    if not (preview := overview(document)):
        return None
    plot = BarChart()
    plot.type = "bar"
    plot.legend = None
    plot.title = preview.heading
    if preview.column.key == "value" and all(
        row.get("value") is not None for row in table.rows[: len(preview.rows)]
    ):
        keys = [c.key for c in table.columns]
        label = keys.index("territory") + 1
        measure = keys.index("value") + 1
        start = header + 1
    else:
        source = book.worksheets[0]
        label, measure, start = 1, 2, 5
    stop = start + len(preview.rows) - 1
    plot.add_data(Reference(source, min_col=measure, min_row=start, max_row=stop))
    plot.set_categories(Reference(source, min_col=label, min_row=start, max_row=stop))
    plot.series[0].graphicalProperties.solidFill = document_colours().bar
    plot.x_axis.scaling.orientation = "maxMin"
    plot.y_axis.crosses = "max"
    return plot


def _trend(book: Workbook, table: Table, source: Worksheet, header: int) -> LineChart:
    """Каждый сопоставимый отрезок имеет собственный диапазон без склейки на границе."""
    plot = LineChart()
    plot.title = gettext("Динамика по годам")
    plot.display_blanks = "gap"
    plot.legend.position = "b"
    years = [int(c.key) for c in periods(table)]
    helper = None
    last = len(years) + 1
    palette = document_colours()
    for i in range(len(table.rows)):
        row = header + 1 + i
        cuts = [
            j + 2
            for j, year in enumerate(years)
            if j and (year in table.breaks_for(i) or year != years[j - 1] + 1)
        ]
        for segment, (start, end) in enumerate(zip([2, *cuts], [*cuts, last + 1], strict=True)):
            data = source
            index = row
            if cuts:
                if helper is None:
                    helper = book.create_sheet(
                        _unique_sheet_name(
                            gettext("Интервалы сопоставимости"), set(book.sheetnames)
                        )
                    )
                    helper.sheet_state = "hidden"
                    plot.visible_cells_only = False
                data = helper
                index = 1 if not helper["A1"].value else helper.max_row + 1
                data.cell(index, 1, safe_cell(table.rows[i]["territory"]))
                for column in range(start, end):
                    if source.cell(row, column).value is not None:
                        cell = source.cell(row, column)
                        data.cell(
                            index, column, f"={quote_sheetname(source.title)}!{cell.coordinate}"
                        )
            ref = Reference(data, min_col=1, min_row=index, max_col=last, max_row=index)
            plot.add_data(ref, from_rows=True, titles_from_data=True)
            line = plot.series[-1]
            colour = palette.series[i]
            line.graphicalProperties.line.solidFill = colour
            line.marker.symbol = ("circle", "square", "diamond")[i]
            line.marker.size = 5
            line.marker.graphicalProperties.solidFill = colour
            line.marker.graphicalProperties.line.solidFill = colour
            line.smooth = False
            if segment:
                plot.legend.legendEntry.append(LegendEntry(idx=len(plot.series) - 1, delete=True))
    plot.set_categories(Reference(source, min_col=2, max_col=last, min_row=header, max_row=header))
    return plot
