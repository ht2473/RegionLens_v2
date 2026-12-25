"""Единая выдача расчётов после проверки доступа к исходным данным."""

from __future__ import annotations

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.utils.translation import gettext

from apps.attest.services import attest_response

from .constants import CONTENT_TYPES, ExportFormat
from .renderers import render
from .reports.base import ReportDocument, format_value, profile_name, project_credit
from .services import Document


def outline(report: ReportDocument) -> HttpResponse:
    """Структура файла и начало таблиц для форматов без просмотра в браузере."""
    tables = []
    for section in report.sections:
        for table in section.tables:
            tables.append(
                {
                    "title": table.title or section.heading,
                    "columns": [c.title for c in table.columns],
                    "rows": [
                        [format_value(row.get(c.key), c) for c in table.columns]
                        for row in table.rows[:5]
                    ],
                    "count": table.row_count,
                    "note": table.note,
                }
            )
    response = JsonResponse(
        {
            "title": report.title,
            "subtitle": report.subtitle,
            "tables": tables,
            "meta": report.meta,
            "summary": report.summary,
        }
    )
    response["Cache-Control"] = "private, no-store"
    return response


def deliver_report(request: HttpRequest, report: ReportDocument, *, slug: str) -> HttpResponse:
    """Файлы анализа и личных исследований. Состав расчёта задаёт страница."""
    fmt = request.GET.get("format", "pdf")
    if fmt not in CONTENT_TYPES or (fmt == ExportFormat.CSV and len(report.tables) != 1):
        return HttpResponse(
            gettext("Неизвестный формат выгрузки"), status=400, content_type="text/plain"
        )
    if request.GET.get("outline") == "1":
        return outline(report)
    report.brief = fmt in (ExportFormat.PDF, ExportFormat.DOCX) and request.GET.get("brief") == "1"
    author = profile_name(request.user) if request.GET.get("author") == "1" else ""
    report.footer = project_credit(author)
    file = Document(render(report, fmt), f"regionlens-{slug}.{fmt}", CONTENT_TYPES[fmt])
    response = HttpResponse(file.payload, content_type=file.content_type)
    response["Content-Disposition"] = file.disposition
    response["Cache-Control"] = "private, no-store"
    attest_response(
        response,
        kind="analytics" if report.calculation else "custom",
        export_format=fmt,
        calculation=report.calculation or None,
    )
    return response
