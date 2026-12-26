"""Добавление к рейтингу печатной карты или распределения с параметрами холста."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from django.http import HttpRequest, QueryDict
from django.utils.translation import gettext as _

from apps.catalog.indicator import describe_series
from apps.catalog.selectors import resolve_series, resolve_territories
from apps.maps.panel import MARKS_SYMBOLS, MODE_GEOGRAPHIC
from apps.maps.panel import build as build_map
from apps.surface.builders import build_distribution
from apps.surface.state import SurfaceState
from apps.warehouse.queries import available_years, series_values_by_territory

from .base import COLUMN_INTEGER, COLUMN_NUMBER, Column, ReportDocument, Section, Table
from .map_picture import picture


def _comparison(
    section: Section, report: ReportDocument, context: dict[str, Any], decimals: int
) -> None:
    """Значения обоих лет и именно та разность, которой соответствует цвет."""
    key = report.calculation["series"]
    year = report.calculation["year"]
    other = context["compare_year"]
    start, end = sorted([year, other])
    reference = {r["territory_code"]: r["value"] for r in series_values_by_territory(key, other)}
    rows = []
    for row in context["rows"]:
        pair = {str(year): row["value"], str(other): reference.get(row["code"])}
        rows.append({"name": row["name"], **pair, "difference": row["mapped"]})
    columns = [
        Column("name", _("Субъект"), width=32),
        Column(str(start), str(start), COLUMN_NUMBER, decimals=decimals),
        Column(str(end), str(end), COLUMN_NUMBER, decimals=decimals),
        Column("difference", _("Изменение значения"), COLUMN_NUMBER, decimals=decimals),
    ]
    section.tables.append(
        Table(
            columns=columns,
            rows=rows,
            title=_("Изменение значения"),
            note=_(
                "Из позднего значения вычитается раннее до округления. "
                "Для долей в процентах разность дана в процентных пунктах."
            ),
        )
    )


def _classes(context: dict[str, Any], decimals: int) -> Table:
    rows = [
        {"lower": interval["lower"], "upper": interval["upper"], "count": interval["count"]}
        for interval in context["intervals"]
    ]
    return Table(
        columns=[
            Column("lower", _("От"), COLUMN_NUMBER, decimals=decimals),
            Column("upper", _("До"), COLUMN_NUMBER, decimals=decimals),
            Column("count", _("Субъектов"), COLUMN_INTEGER),
        ],
        rows=rows,
        title=_("Границы классов"),
        note=_(
            "Верхняя граница включена только в последний класс. Класс определяется до округления."
        ),
    )


def add_map(report: ReportDocument, parameters: dict[str, Any]) -> None:
    """Тот же выбор, классификация и единицы, что на интерактивной странице."""
    from .builders import ReportParameterError

    calc = report.calculation
    key = calc["series"]
    series = resolve_series(key)
    if not series or series.key != key:
        raise ReportParameterError(_("Ряд наблюдений не найден"))
    if calc["district"]:
        raise ReportParameterError(_("Карта и распределение доступны для всех округов вместе."))
    year = calc["year"]
    selected = resolve_territories(str(parameters.get("regions") or "").split(","))
    state = SurfaceState(series=series, year=year, years=available_years(key), territories=selected)
    request = HttpRequest()
    query = {
        name: str(parameters[name])
        for name in ("classes", "method", "mode", "marks", "compare")
        if parameters.get(name)
    }
    request.GET = QueryDict(urlencode(query))
    distribution = parameters["view"] == "distribution"
    context = build_distribution(request, state) if distribution else build_map(request, state)
    other = context["compare_year"]
    if parameters.get("compare") and not other:
        raise ReportParameterError(_("Выберите другой доступный год сравнения."))
    calc.update(
        view=parameters["view"],
        compare=other,
        method=context["method"],
        classes=context["class_count"],
        regions=state.codes,
    )
    if not distribution:
        calc.update(mode=context["mode"], marks=context["marks"])
    item = describe_series(series)
    heading = _("Распределение") if distribution else _("Карта")
    report.title = f"{heading} · {report.tables[0].title}"
    report.subtitle = _("Рейтинг") + " · " + report.subtitle
    section = Section(heading=heading)
    report.sections.insert(0, section)
    if not distribution and context["mode"] == MODE_GEOGRAPHIC:
        geometry = context["boundaries_meta"]
        report.meta.append(
            (
                _("Границы"),
                " · ".join(filter(None, [geometry.get("source"), geometry.get("licence")])),
            )
        )
    _fill(section, report, context, item, distribution=distribution)
    if selected and section.images:
        section.paragraphs.append(_("Выделены") + " — " + ", ".join(t.name for t in selected))


def _fill(
    section: Section,
    report: ReportDocument,
    context: dict[str, Any],
    item: Any,
    *,
    distribution: bool,
) -> None:
    other = context["compare_year"]
    year = report.calculation["year"]
    symbols = context.get("marks") == MARKS_SYMBOLS
    if other:
        _comparison(section, report, context, item.precision)
        values = [r["mapped"] for r in context["rows"] if r["mapped"] is not None]
        report.summary = _(
            "Изменение за %(start)s–%(end)s годы. "
            "Регионов с данными за оба года — %(count)s, из них с ростом — %(growth)s."
        ) % {
            "start": context["period_start"],
            "end": context["period_end"],
            "count": len(values),
            "growth": sum(value > 0 for value in values),
        }
    elif context.get("finding"):
        report.summary = str(context["finding"])
    if not context["classification"] and not symbols:
        section.paragraphs.append(_("Значений слишком мало, чтобы построить шкалу."))
        return
    if symbols:
        legend = _(
            "Площадь круга — значение. "
            "Радиус малых кругов ограничен снизу. При нуле круг отсутствует."
        )
    else:
        legend = _("После границ каждого интервала указано число регионов.")
        report.sections.append(Section(tables=[_classes(context, item.precision + 1)]))
    if distribution:
        legend = _("Одна точка — один регион.") + " " + legend
        if not other and context.get("statistics"):
            legend += " " + _("Вертикальные линии отмечают квартили и медиану.")
        context["statistics"] = {} if other else context.get("statistics") or {}
    unit = _("п. п.") if other and item.is_percentage else item.unit_label
    scale = " · ".join(map(str, context["scale_summary"])) if not symbols else ""
    caption = " · ".join(filter(None, [scale, None if other else str(year), unit]))
    section.images.append(picture(context, distribution=distribution, decimals=item.precision))
    section.captions.append(caption)
    section.paragraphs.append(legend)
