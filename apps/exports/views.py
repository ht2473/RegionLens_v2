"""Выдача документов файлом по параметрам страницы."""

from __future__ import annotations

from django.http import Http404, HttpRequest, HttpResponse
from django.urls import reverse
from django.utils.translation import gettext
from django.views.generic import View

from apps.attest.services import attest_response
from apps.core.throttle import allow
from apps.warehouse.duckdb_client import WarehouseNotBuiltError
from apps.warehouse.routing import exportable, is_user_key

from .constants import REPORT_KINDS_BY_CODE, ExportFormat
from .delivery import outline
from .reports import ReportParameterError, build_report
from .reports.base import profile_name
from .services import MAX_ROWS, DocumentRequestError, build_document, default_parameters

# Предел документов с одного адреса за окно в секундах.
DOCUMENT_LIMIT = 60
DOCUMENT_WINDOW = 600


class DocumentView(View):
    """
    Документ по параметрам страницы; формат — параметром ``format``, у ``data.csv`` — CSV.

    Отказ объясняется текстом, а не пустым файлом.
    """

    fixed_format: str = ""

    def get(self, request: HttpRequest) -> HttpResponse:
        """Собрать документ и отдать его файлом."""
        kind = request.GET.get("kind", "")
        if kind not in REPORT_KINDS_BY_CODE:
            raise Http404("Неизвестный вид выгрузки")
        export_format = self.fixed_format or request.GET.get("format", ExportFormat.CSV)
        if export_format not in ExportFormat.values:
            raise Http404("Неизвестный формат выгрузки")

        # Ряд чужой таблицы — как несуществующий: 404, а не отказ с объяснением; так же —
        # таблица, открытая закрытой ссылкой без права скачивать.
        series = request.GET.get("series", "")
        if is_user_key(series) and not exportable(series):
            raise Http404("Ряд не найден")

        if not allow(request, "documents", limit=DOCUMENT_LIMIT, window=DOCUMENT_WINDOW):
            return _refusal(
                gettext("Слишком много выгрузок подряд. Повторите через несколько минут."), 429
            )

        try:
            params = default_parameters(kind, request.GET)
            if not self.fixed_format and request.GET.get("outline") == "1":
                report = build_report(kind, params, max_rows=MAX_ROWS)
                if kind == "territory" and export_format == "csv":
                    index = {"main": 3, "strengths": 1, "weaknesses": 2}.get(params["section"])
                    if index is None:
                        return _refusal(gettext("Неизвестный раздел паспорта"), 400)
                    report.sections = [report.sections[index]]
                return outline(report)
            document = build_document(
                kind,
                export_format,
                params,
                profile=profile_name(request.user) if request.GET.get("author") == "1" else "",
                brief=request.GET.get("brief") == "1",
            )
        except (DocumentRequestError, ReportParameterError) as error:
            return _refusal(error.public_message, 400)
        except WarehouseNotBuiltError:
            return _refusal(gettext("Данные ещё не загружены"), 503)

        response = HttpResponse(document.payload, content_type=document.content_type)
        response["Content-Disposition"] = document.disposition
        response["Cache-Control"] = "private, no-store"
        # С CSV передаём ссылку на книгу с реквизитами того же запроса.
        back = request.META.get("HTTP_REFERER", "")
        if export_format == ExportFormat.CSV:
            query = request.GET.copy()
            query["format"] = ExportFormat.XLSX
            metadata = request.build_absolute_uri(reverse("exports:document", query=query))
            response["Link"] = f'<{metadata}>; rel="describedby"'
        elif back:
            response["Link"] = f'<{back}>; rel="describedby"'
        attest_response(
            response,
            kind="custom" if is_user_key(series) else kind,
            export_format=export_format,
            calculation=None if is_user_key(series) else document.calculation,
        )
        return response


class DataDownloadView(DocumentView):
    """Числа таблицей по короткому адресу ``data.csv``."""

    fixed_format = ExportFormat.CSV


def _refusal(message: str, status: int) -> HttpResponse:
    """Ответ с объяснением отказа."""
    return HttpResponse(message, status=status, content_type="text/plain; charset=utf-8")
