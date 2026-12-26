"""Кнопка выгрузки с форматами из описания вида документа и право выгружать ряд."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from django import template
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from ..constants import ExportFormat
from ..services import available_formats

register = template.Library()

# Пояснения к форматам: чем один отличается от другого для того, кто выбирает.
FORMAT_HINTS: dict[str, Any] = {
    ExportFormat.HTML: _("графики и таблицы без подключения к сети"),
    ExportFormat.CSV: _("для расчётов: разделитель — запятая, десятичный — точка"),
    ExportFormat.XLSX: _("таблица для Excel"),
    ExportFormat.DOCX: _("для редактирования и комментариев"),
    ExportFormat.ZIP: _("все таблицы CSV и описание расчёта"),
    ExportFormat.PDF: _("готовый к печати документ"),
}


@register.inclusion_tag("exports/partials/_export_button.html")
def export_button(
    kind: str,
    *,
    series: str = "",
    territory: str = "",
    year: Any = "",
    title: str = "",
    ascending: Any = False,
    order: str = "",
    district: str = "",
    base: Any = "",
    periods: Any = (),
    regions: Any = (),
    view: str = "",
    settings: Any = None,
    menu_id: str = "export-menu",
) -> dict[str, Any]:
    """
    Меню выгрузки по параметрам текущей страницы: каждый пункт — ссылка на готовый файл.

    ``ascending`` — обратный порядок рейтинга, как на холсте.
    """
    query: dict[str, str] = {"kind": kind, "series": series, "territory": territory}
    if view:
        query["view"] = view
        if settings and view in {"map", "distribution"}:
            fields = ("compare", "classes", "method", "mode", "marks")
            query.update({field: settings[field] for field in fields if settings.get(field)})
    if year not in (None, ""):
        query["year"] = str(int(year))
    if ascending:
        query["ascending"] = "1"
    elif order == "desc":
        query["order"] = "desc"
    if district:
        query["district"] = district
    if base:
        query["base"] = str(base)
    if periods:
        query["periods"] = ",".join(map(str, periods))
    if regions:
        query["regions"] = ",".join(regions)
    params = {name: value for name, value in query.items() if value}

    options = [
        {
            "format": code,
            "label": label,
            "hint": FORMAT_HINTS.get(code, ""),
            "url": reverse("exports:document") + "?" + urlencode({**params, "format": code}),
        }
        for code, label in available_formats(kind)
    ]
    if kind == "territory":
        csv = next(option for option in options if option["format"] == "csv")
        csv["label"] = _("Основные показатели (CSV)")
        for section, label in (
            ("strengths", _("Сильные стороны (CSV)")),
            ("weaknesses", _("Слабые стороны (CSV)")),
        ):
            options.append({**csv, "label": label, "url": csv["url"] + "&section=" + section})
    return {
        "menu_id": menu_id,
        "export_options": options,
        "export_title": title,
        "export_kind": kind,
    }


@register.inclusion_tag("exports/partials/_export_button.html")
def report_menu(endpoint: str) -> dict[str, Any]:
    """Полный результат анализа, включая отдельные таблицы в архиве."""
    sep = "&" if "?" in endpoint else "?"
    formats = [
        ExportFormat.PDF,
        ExportFormat.HTML,
        ExportFormat.DOCX,
        ExportFormat.XLSX,
        ExportFormat.ZIP,
    ]
    return {
        "export_kind": "analysis",
        "export_options": [
            {
                "format": code,
                "label": code.label,
                "hint": FORMAT_HINTS[code],
                "url": f"{endpoint}{sep}format={code}",
            }
            for code in formats
        ],
    }


@register.filter
def exportable(series: Any) -> bool:
    """Ряд можно выгрузить: склада — всегда, своей таблицы — владельцу или по разрешению ссылки."""
    from apps.warehouse.routing import exportable as allowed

    key = getattr(series, "key", series)
    return bool(key) and allowed(str(key))
