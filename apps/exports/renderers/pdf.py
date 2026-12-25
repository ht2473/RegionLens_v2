"""
Вывод отчёта в PDF потоком элементов Platypus.

Широкая таблица режется по столбцам, первый столбец повторяется в каждой части.
"""

from __future__ import annotations

import io
import math
from typing import Any

from django.utils.translation import gettext
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    CondPageBreak,
    Image,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    TableStyle,
)
from reportlab.platypus import (
    Table as PdfTable,
)

from ..reports.base import Column, ReportDocument, Table, format_value
from .figures import figure
from .fonts import register_report_fonts
from .overview import publication, summary, transpose
from .palette import document_colours

# Начиная с этого числа столбцов страница разворачивается в альбомную ориентацию.
LANDSCAPE_COLUMN_LIMIT = 11

# Наибольшее число столбцов в одной части широкой таблицы, не считая повторяемого первого.
MAX_COLUMNS_PER_CHUNK = 11

BODY_FONT_SIZE = 8.5
HEADER_FONT_SIZE = 8.5
PAGE_MARGIN = 14 * mm


def render(document: ReportDocument) -> bytes:
    """Собрать документ PDF по отчёту."""
    regular, bold = register_report_fonts()
    styles = _build_styles(regular, bold)

    visual = figure(document)
    document = publication(document)
    wide = any(len(transpose(table).columns) > LANDSCAPE_COLUMN_LIMIT for table in document.tables)
    page_size = landscape(A4) if wide else A4

    buffer = io.BytesIO()
    template = SimpleDocTemplate(
        buffer,
        pagesize=page_size,
        leftMargin=PAGE_MARGIN,
        rightMargin=PAGE_MARGIN,
        topMargin=PAGE_MARGIN,
        bottomMargin=PAGE_MARGIN + 6 * mm,
        title=document.title,
        author=document.footer,
    )

    story: list[Any] = [Paragraph(_escape(document.title), styles["title"])]
    if document.subtitle:
        story.append(Paragraph(_escape(document.subtitle), styles["subtitle"]))
    story.append(Spacer(1, 4 * mm))
    if lead := summary(document):
        story.append(Paragraph(_escape(lead), styles["lead"]))
    if visual:
        heading, drawing = visual
        story.append(KeepTogether([Paragraph(_escape(heading), styles["heading"]), drawing]))
        story.append(Spacer(1, 4 * mm))
    cover = document.calculation.get("view") in ("map", "distribution")
    if document.meta and not cover:
        story.append(_meta_table(document, styles, page_size))
        story.append(Spacer(1, 4 * mm))
    # keepWithNext рядом с длинной таблицей переносит всю группу на новый лист.
    # Оставляем место под заголовки, шапку и первые строки, а остальные переносим.
    table_heading = ParagraphStyle("table-heading", parent=styles["heading"], keepWithNext=False)
    for index, section in enumerate(document.sections):
        starts_with_table = bool(section.tables and not section.paragraphs and not section.images)
        if starts_with_table:
            story.append(CondPageBreak(140))
        if section.heading:
            style = table_heading if starts_with_table else styles["heading"]
            story.append(Paragraph(_escape(section.heading), style))
        for paragraph in section.paragraphs:
            story.append(Paragraph(_escape(paragraph), styles["body"]))
        for picture, caption in section.figures():
            story.append(_image(picture, caption, styles, page_size))
        if cover and index == 0 and document.meta:
            story.append(_meta_table(document, styles, page_size))
            story.append(Spacer(1, 4 * mm))
        for table in section.tables:
            story.append(CondPageBreak(100))
            if table.title and table.title != section.heading and table.title not in document.title:
                story.append(Paragraph(_escape(table.title), table_heading))
            story.extend(_table_flowables(transpose(table), styles, page_size))

    template.build(
        story,
        onFirstPage=lambda canvas, doc: _draw_footer(canvas, doc, document.footer, regular),
        onLaterPages=lambda canvas, doc: _draw_footer(canvas, doc, document.footer, regular),
    )
    return buffer.getvalue()


# ---------------------------------------------------------------------------------------
# Стили и элементы
# ---------------------------------------------------------------------------------------


def _colour(value: str) -> colors.Color:
    """Цвет reportlab по шестнадцатеричной записи без «#»."""
    return colors.HexColor(f"#{value}")


def _build_styles(regular: str, bold: str) -> dict[str, ParagraphStyle]:
    """Собрать набор стилей документа на подобранных шрифтах."""
    palette = document_colours()
    base = ParagraphStyle(
        "rl-base", parent=getSampleStyleSheet()["BodyText"], textColor=_colour(palette.text)
    )
    return {
        "title": ParagraphStyle(
            "rl-title", parent=base, fontName=bold, fontSize=19, leading=23, spaceAfter=3
        ),
        "subtitle": ParagraphStyle(
            "rl-subtitle",
            parent=base,
            fontName=regular,
            fontSize=10,
            leading=13,
            textColor=_colour(palette.muted),
        ),
        "lead": ParagraphStyle(
            "rl-lead",
            parent=base,
            fontName=regular,
            fontSize=11,
            leading=15,
            borderPadding=8,
            backColor=_colour(palette.stripe),
            spaceBefore=6,
            spaceAfter=15,
            leftIndent=8,
            rightIndent=8,
        ),
        "heading": ParagraphStyle(
            "rl-heading",
            parent=base,
            fontName=bold,
            fontSize=12,
            textColor=_colour(palette.bar),
            leading=15,
            keepWithNext=True,
            spaceBefore=8,
            spaceAfter=3,
        ),
        "body": ParagraphStyle(
            "rl-body", parent=base, fontName=regular, fontSize=9, leading=12, spaceAfter=3
        ),
        "note": ParagraphStyle(
            "rl-note",
            parent=base,
            fontName=regular,
            fontSize=8,
            leading=10,
            textColor=_colour(palette.muted),
        ),
        "cell": ParagraphStyle(
            "rl-cell", parent=base, fontName=regular, fontSize=BODY_FONT_SIZE, leading=10.4
        ),
        "number": ParagraphStyle(
            "rl-number",
            parent=base,
            fontName=regular,
            fontSize=BODY_FONT_SIZE,
            leading=10.4,
            alignment=TA_RIGHT,
        ),
        "cell-header": ParagraphStyle(
            "rl-cell-header",
            parent=base,
            fontName=bold,
            fontSize=HEADER_FONT_SIZE,
            leading=10.4,
            textColor=_colour(palette.header_text),
            alignment=TA_LEFT,
        ),
    }


def _image(
    data: bytes, caption: str, styles: dict[str, ParagraphStyle], page_size: tuple[float, float]
) -> KeepTogether:
    """Сохранить пропорции иллюстрации и подпись на том же листе."""
    w, h = ImageReader(io.BytesIO(data)).getSize()
    scale = min((page_size[0] - 2 * PAGE_MARGIN - 12) / w, page_size[1] * 0.55 / h)
    return KeepTogether(
        [
            Image(io.BytesIO(data), w * scale, h * scale),
            Paragraph(_escape(caption), styles["note"]),
            Spacer(1, 3 * mm),
        ]
    )


def _meta_table(
    document: ReportDocument,
    styles: dict[str, ParagraphStyle],
    page_size: tuple[float, float],
) -> PdfTable:
    """Построить таблицу реквизитов отчёта."""
    available = page_size[0] - 2 * PAGE_MARGIN - 12
    rows = [
        [Paragraph(_escape(label), styles["note"]), Paragraph(_escape(value), styles["note"])]
        for label, value in document.meta
    ]
    table = PdfTable(rows, colWidths=[available * 0.28, available * 0.72], hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (0, 0), (-1, -2), 0.25, _colour(document_colours().rule)),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    return table


def _table_flowables(
    table: Table,
    styles: dict[str, ParagraphStyle],
    page_size: tuple[float, float],
) -> list[object]:
    """Построить элементы одной таблицы отчёта, при необходимости разрезав её."""
    flowables: list[object] = []
    if table.note:
        flowables.append(
            Paragraph(
                _escape(table.note),
                ParagraphStyle("table-note", parent=styles["note"], spaceAfter=4),
            )
        )

    chunks = _split_columns(table.columns)
    for index, chunk in enumerate(chunks):
        if index:
            if len(table.rows) > 10:  # noqa: PLR2004
                flowables.append(PageBreak())
            flowables.append(
                Paragraph(
                    _escape(f"{table.title} · {index + 1}/{len(chunks)}"),
                    styles["heading"],
                )
            )
        flowables.append(_render_chunk(table, chunk, styles, page_size))

    return flowables


def _render_chunk(
    table: Table,
    columns: list[Column],
    styles: dict[str, ParagraphStyle],
    page_size: tuple[float, float],
) -> PdfTable:
    """Построить таблицу из подмножества столбцов."""
    numeric_head = ParagraphStyle("numeric-head", parent=styles["cell-header"], alignment=TA_RIGHT)
    data = [
        [
            Paragraph(
                _escape(column.title), numeric_head if column.is_numeric else styles["cell-header"]
            )
            for column in columns
        ]
    ]
    for row in table.rows:
        data.append(
            [
                Paragraph(
                    _escape(format_value(row.get(column.key), column)).replace(" ", "&#160;")
                    if column.is_numeric
                    else _escape(format_value(row.get(column.key), column)),
                    styles["number" if column.is_numeric else "cell"],
                )
                for column in columns
            ]
        )

    available = page_size[0] - 2 * PAGE_MARGIN - 12
    total_width = sum(column.width for column in columns) or 1
    widths = [available * column.width / total_width for column in columns]
    for cells in data[1:]:
        for cell, column, width in zip(cells, columns, widths, strict=True):
            if column.is_numeric and (length := cell.minWidth()) > width - 6:
                cell.style = ParagraphStyle(
                    "fit", parent=cell.style, fontSize=BODY_FONT_SIZE * (width - 6) / length
                )

    palette = document_colours()
    pdf_table = PdfTable(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    pdf_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), _colour(palette.header)),
                ("LINEBELOW", (0, 0), (-1, 0), 0.6, _colour(palette.header_rule)),
                ("LINEBELOW", (0, 1), (-1, -1), 0.25, _colour(palette.rule)),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [_colour(palette.paper), _colour(palette.stripe)],
                ),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    pdf_table.spaceAfter = 4 * mm
    return pdf_table


def _split_columns(columns: list[Column]) -> list[list[Column]]:
    """Разрезать перечень столбцов на части по странице, повторяя первый в каждой."""
    if len(columns) <= MAX_COLUMNS_PER_CHUNK + 1:
        return [columns]

    first, rest = columns[0], columns[1:]
    size = math.ceil(len(rest) / math.ceil(len(rest) / MAX_COLUMNS_PER_CHUNK))
    return [[first, *rest[start : start + size]] for start in range(0, len(rest), size)]


def _draw_footer(canvas: Any, doc: Any, text: str, font: str) -> None:
    """Нарисовать колонтитул с реквизитами системы и номером страницы."""
    canvas.saveState()
    canvas.setFont(font, 7)
    canvas.setFillColor(_colour(document_colours().muted))
    width = doc.pagesize[0]
    y = doc.pagesize[1] - 10 * mm
    palette = document_colours()
    canvas.setStrokeColor(_colour(palette.rule))
    canvas.line(PAGE_MARGIN, y - 5, width - PAGE_MARGIN, y - 5)
    canvas.setFillColor(_colour(palette.bar))
    canvas.setFont(register_report_fonts()[1], 9)
    canvas.drawString(PAGE_MARGIN, y, "RegionLens")
    canvas.setStrokeColor(_colour(palette.series[0]))
    canvas.line(PAGE_MARGIN, y - 5, PAGE_MARGIN + 52, y - 5)
    canvas.setFont(font, 8)
    caption = Paragraph(
        _escape(text),
        ParagraphStyle(
            "footer",
            fontName=font,
            fontSize=7,
            leading=10.4,
            textColor=_colour(document_colours().muted),
        ),
    )
    caption.wrap(width - 2 * PAGE_MARGIN - 42, 12 * mm)
    caption.drawOn(canvas, PAGE_MARGIN, 8 * mm)
    canvas.drawRightString(
        width - PAGE_MARGIN,
        8 * mm,
        gettext("с. %(page)s") % {"page": doc.page},
    )
    canvas.restoreState()


def _escape(value: str) -> str:
    """Экранировать ``&``, ``<`` и ``>`` для разметки Paragraph."""
    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
