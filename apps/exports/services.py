"""Сборка документов выгрузки в ответ на запрос, без входа и без очереди."""

from __future__ import annotations

import urllib.parse
from dataclasses import dataclass, field
from typing import Any

from django.utils.translation import gettext

from .constants import CONTENT_TYPES, REPORT_KINDS_BY_CODE, ExportFormat, ReportKind
from .renderers import render
from .reports import build_report
from .reports.base import project_credit

# Предел строк в документе — с запасом, против ошибки в построителе.
MAX_ROWS = 5_000


class DocumentRequestError(ValueError):
    """Документ не может быть собран: вид или формат неизвестен, параметры неполны."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.public_message = message


@dataclass(frozen=True, slots=True)
class Document:
    """Собранный файл вместе с тем, что нужно для его выдачи."""

    payload: bytes
    filename: str
    content_type: str
    calculation: dict[str, Any] = field(default_factory=dict)

    @property
    def disposition(self) -> str:
        """Заголовок выдачи файла: имя обычным полем и полем с кодировкой."""
        quoted = urllib.parse.quote(self.filename)
        return f"attachment; filename=\"{self.filename}\"; filename*=UTF-8''{quoted}"


def build_document(
    kind: str,
    export_format: str,
    parameters: dict[str, Any],
    *,
    site_url: str = "",
    profile: str = "",
    brief: bool = False,
) -> Document:
    """Собрать документ указанного вида и формата; отказы — исключениями построителя."""
    descriptor = REPORT_KINDS_BY_CODE.get(kind)
    if descriptor is None:
        raise DocumentRequestError(gettext("Неизвестный вид выгрузки"))
    if export_format != ExportFormat.CSV and export_format not in descriptor.formats:
        raise DocumentRequestError(gettext("Этот вид выгрузки не собирается в выбранном формате"))

    missing = [name for name in descriptor.required if not parameters.get(name)]
    if missing:
        raise DocumentRequestError(
            gettext("Не заданы обязательные параметры: %(names)s") % {"names": ", ".join(missing)}
        )

    report = build_report(kind, parameters, max_rows=MAX_ROWS)
    if kind == ReportKind.TERRITORY and export_format == ExportFormat.CSV:
        sections = {"main": 3, "strengths": 1, "weaknesses": 2}
        choice = parameters.get("section", "main")
        if choice not in sections:
            raise DocumentRequestError(gettext("Неизвестный раздел паспорта"))
        report.sections = [report.sections[sections[choice]]]
        report.calculation["section"] = choice
    report.brief = brief and export_format in (ExportFormat.PDF, ExportFormat.DOCX)
    report.footer = project_credit(profile)
    if site_url:
        report.footer = f"{report.footer} · {site_url}"
    return Document(
        calculation=report.calculation,
        payload=render(report, export_format),
        filename=download_name(kind, export_format, {**parameters, **report.calculation}),
        content_type=CONTENT_TYPES[export_format],
    )


def download_name(kind: str, export_format: str, parameters: dict[str, Any]) -> str:
    """Имя файла: вид выгрузки, ряд, территория и год."""
    view = parameters.get("view")
    parts = ["regionlens", view if view in ("map", "distribution", "lens", "pair") else kind]
    # Ключ ряда содержит двоеточие, недопустимое в имени файла в Windows.
    series = str(parameters.get("series", "")).replace(":", "-")
    territory = str(parameters.get("territory", ""))
    year = str(parameters.get("year", ""))
    parts.extend(
        part
        for part in (
            series,
            territory,
            year,
            parameters.get("section") if export_format == ExportFormat.CSV else "",
        )
        if part
    )
    return "-".join(parts) + f".{export_format}"


def default_parameters(kind: str, source: Any) -> dict[str, Any]:
    """Собрать параметры документа из строки запроса страницы, где стоит кнопка."""
    parameters: dict[str, Any] = {}
    if kind in {ReportKind.SERIES, ReportKind.MONTHLY, ReportKind.RANKING}:
        parameters["series"] = source.get("series", "")
    if kind == ReportKind.SERIES:
        if source.get("view") in ("lens", "pair"):
            parameters["view"] = source["view"]
        if str(source.get("year", "")).isdigit():
            parameters["year"] = source.get("year")
        for name in ("first_year", "last_year", "regions", "periods"):
            if source.get(name):
                parameters[name] = source.get(name)
    if kind == ReportKind.RANKING:
        _ranking_options(parameters, source)
    if kind == ReportKind.TERRITORY:
        parameters["territory"] = source.get("territory", "")
        parameters["section"] = source.get("section", "main")
    return parameters


def available_formats(kind: str) -> list[tuple[str, str]]:
    """Форматы документа указанного вида; CSV — первым."""
    descriptor = REPORT_KINDS_BY_CODE.get(kind)
    if descriptor is None:
        return []
    labels = dict(ExportFormat.choices)
    return [(item, str(labels[item])) for item in (ExportFormat.CSV, *descriptor.formats)]


def _ranking_options(parameters: dict[str, Any], source: Any) -> None:
    if source.get("year"):
        parameters["year"] = source.get("year")
    if source.get("view") in ("map", "distribution"):
        for name in ("view", "compare", "classes", "method", "mode", "marks", "regions"):
            if source.get(name):
                parameters[name] = source[name]
    # Порядок, год сравнения и округ — как на странице; без порядка — по смыслу показателя.
    if source.get("order") in ("asc", "desc"):
        parameters["order"] = source.get("order")
    elif source.get("ascending"):
        parameters["ascending"] = True
    for name in ("base", "district"):
        if source.get(name):
            parameters[name] = source.get(name)
    if parameters.get("compare"):
        parameters["base"] = parameters["compare"]
