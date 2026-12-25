"""
Ответы-шаблоны на разобранный запрос: числа — из склада и справочников, без сочинённого
текста; у каждого ответа — ссылка на полный вид.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from django.urls import reverse
from django.utils.translation import gettext as _

from apps.search import parse as kinds
from apps.search.parse import Reading

# Сколько регионов в перечнях «больше всего» и «меньше всего».
LEADERS = 3
# За сколько лет изменение в ответе о динамике.
TREND_YEARS = 5
# Наименьшее число регионов с обоими значениями для ответа о связи.
MIN_PAIRS = 30
# Показатели сравнения двух регионов без названного показателя: плитки главной.
COMPARE_HEADLINE = 6
# Границы силы связи по модулю коэффициента и уровень значимости.
WEAK, STRONG = 0.3, 0.6
SIGNIFICANCE = 0.05


def build(reading: Reading, home_code: str | None = None) -> dict[str, Any] | None:
    """Ответ на запрос или ``None``, если вид ответа — «нет в данных» или склад не собран."""
    from apps.warehouse.duckdb_client import WarehouseNotBuiltError

    builders: dict[str, Any] = {
        kinds.RANK: _rank,
        kinds.VALUE: _value,
        kinds.COMPARE: _compare,
        kinds.TREND: _trend,
        kinds.RELATION: _relation,
        kinds.REGION: _region,
        kinds.DEFINE: _define,
        kinds.METHOD: _method,
    }
    builder = builders.get(reading.kind)
    if builder is None or not kinds.feasible(reading):
        return None
    if (
        reading.unrelated
        or reading.city
        or reading.unknown_region
        or any(len(place.codes) > 1 for place in reading.places)
    ):
        return None
    try:
        if reading.month is not None:
            answer = _monthly(reading)
        else:
            answer = _rank(reading, home_code) if reading.kind == kinds.RANK else builder(reading)
    except WarehouseNotBuiltError:
        return None
    if answer is not None:
        answer["kind"] = reading.kind
    return answer


# --- Общее ---------------------------------------------------------------------------------


def _item(key: str) -> Any:
    """
    Показатель основного набора по ключу; ряд полного перечня описывается источником —
    без оценки «лучше/хуже».
    """
    from apps.catalog.indicator import describe_series
    from apps.catalog.models import Series
    from apps.warehouse.queries import featured_set

    featured = featured_set().by_key().get(key)
    if featured is not None:
        return featured
    return describe_series(Series.objects.select_related("indicator").get(key=key))


def _territories(codes: list[str]) -> dict[str, Any]:
    """Территории справочника по кодам."""
    from apps.catalog.models import Territory

    return {territory.code: territory for territory in Territory.objects.filter(code__in=codes)}


def _frames(item: Any) -> dict[str, Any]:
    """Кадры живой карты ряда: значения, места и крайние по годам."""
    from apps.core.showcase import live_frames

    return live_frames(item)


def _missing(alternative: int | None = None) -> dict[str, Any]:
    """Пропуск с предложением доступного года."""
    return {"missing": True, "alternative": alternative}


def _url(name: str, **params: Any) -> str:
    """Адрес полного вида с параметрами; перечни — повторяющимся параметром."""
    pairs: list[tuple[str, Any]] = []
    for key, value in params.items():
        if value in (None, "", []):
            continue
        pairs += [(key, item) for item in value] if isinstance(value, list) else [(key, value)]
    return reverse(name) + (f"?{urlencode(pairs)}" if pairs else "")


def _timeline(key: str, code: str) -> list[dict[str, Any]]:
    """Значения ряда по годам для территории."""
    from apps.warehouse.queries import series_timeline

    return series_timeline(key, code)


def _breaks(key: str, codes: list[str]) -> dict[str, list[int]]:
    """Учесть смену состава субъектов только для страны и явно указанных регионов."""
    from apps.catalog.constants import BreakKind
    from apps.catalog.models import SeriesBreak

    result: dict[str, set[int]] = {code: set() for code in codes}
    rows = SeriesBreak.objects.filter(series__key=key).values_list(
        "year", "kind", "territory__code"
    )
    for year, kind, territory in rows:
        for code in codes:
            if territory == code or (
                not territory and (code == "RU" or kind != BreakKind.TERRITORY)
            ):
                result[code].add(year)
    return {code: sorted(years) for code, years in result.items()}


def _spark(
    values: dict[int, float], breaks: list[int], last: int, first: int | None = None
) -> dict[str, Any] | None:
    """Сохранить запрошенный период, включая пропущенные годы."""
    from apps.core.charts import annual_spark

    return annual_spark(
        [{"year": year, "value": value} for year, value in values.items() if year <= last],
        breaks,
        period=(first, last) if first is not None else None,
    )


def _values(rows: list[dict[str, Any]]) -> dict[int, float]:
    """Годы с опубликованными значениями ряда."""
    return {row["year"]: row["value"] for row in rows if row["value"] is not None}


# --- Где больше и где меньше ---------------------------------------------------------------


def _rank(reading: Reading, home_code: str | None) -> dict[str, Any] | None:
    item = _item(reading.series[0])
    frames = _frames(item)
    years = frames["years"]
    latest = years[-1] if years else None
    year = reading.year if reading.year is not None else latest
    if reading.year is not None and year not in years:
        return _missing(latest)
    if year is None:
        return None
    frame = frames["frames"][str(year)]

    def rows(leaders: list[list[Any]]) -> list[dict[str, Any]]:
        return [
            {
                "name": frames["names"][index],
                "href": frames["links"][index],
                "value": frame["values"][index],
                "bar": bar,
            }
            for index, bar in leaders[:LEADERS]
        ]

    mine = None
    place = reading.codes[0] if reading.codes else home_code
    if place in frames["codes"]:
        index = frames["codes"].index(place)
        if frame["values"][index]:
            mine = {"name": frames["names"][index], "place": frame["places"][index]}
    return {
        "template": "search/answers/_rank.html",
        "item": item,
        "year": year,
        "top": rows(frame["top"]),
        "bottom": rows(frame["bottom"]),
        "country": frame["country"],
        "mine": mine,
        "link": _url("rankings:index", series=item.key, year=year, territory=reading.codes),
        "link_label": _("Весь рейтинг"),
    }


# --- Значение в регионе ----------------------------------------------------------------------


def _value(reading: Reading) -> dict[str, Any] | None:
    item = _item(reading.series[0])
    code = reading.codes[0]
    territory = _territories([code]).get(code)
    if territory is None:
        return None
    values = _values(_timeline(item.key, code))
    latest = max(values, default=None)
    year = reading.year if reading.year is not None else latest
    if reading.year is not None and year not in values:
        return _missing(latest)
    if year is None:
        return None
    value = values[year]
    frames = _frames(item)
    position: dict[str, Any] = {}
    frame = frames["frames"].get(str(year))
    if frame and code in frames["codes"]:
        index = frames["codes"].index(code)
        position = {
            "place": frame["places"][index],
            "standing": frame["standings"][index],
            "tone": frame["tones"][index] or "neutral",
            "versus": frame["versus"][index],
        }
    return {
        "template": "search/answers/_value.html",
        "item": item,
        "territory": territory,
        "year": year,
        "value": _number(item, value),
        "country": frame["country"] if frame else "",
        "position": position,
        "spark": _spark(values, _breaks(item.key, [code])[code], year),
        "first_year": min(values),
        "link": _url("rankings:index", series=item.key, territory=code, year=year),
        "link_label": _("Место среди регионов"),
        "passport": reverse("catalog:territory-detail", kwargs={"slug": territory.slug}),
    }


def _number(item: Any, value: float) -> str:
    """Значение с точностью показателя."""
    from apps.core.templatetags.formatting import ru_number

    return ru_number(value, item.precision)


def _monthly(reading: Reading) -> dict[str, Any] | None:  # noqa: PLR0911 - доступность периода
    """Значение за явно указанный месяц или срез на указанную дату."""
    from datetime import date

    from apps.catalog.monthly import monthly_spec, period_text, value_text
    from apps.warehouse.queries.monthly import month_timeline

    if not reading.series or len(reading.codes) != 1 or reading.kind != kinds.VALUE:
        return None
    if reading.year is None or reading.month is None:
        return None
    year, month = reading.year, reading.month
    try:
        requested = date(year, month, reading.day if reading.day is not None else 1)
    except ValueError:
        return {"invalid_date": True, "alternative": None}
    spec = monthly_spec(reading.series[0])
    if spec is None:
        return _missing()
    if reading.day is not None:
        if requested.day != 1 or spec.style not in {"stock", "month_start"}:
            return _missing()
        if spec.style == "stock":
            year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    code = reading.codes[0]
    territory = _territories([code]).get(code)
    if territory is None:
        return None
    rows = month_timeline(spec.key, code, spec.kind)
    row = next((row for row in rows if (row["year"], row["month"]) == (year, month)), None)
    if row is None or row["value"] is None:
        return _missing()
    item = _item(spec.key)
    from apps.catalog.models import Series

    slug = Series.objects.values_list("indicator__slug", flat=True).get(key=spec.key)
    link = reverse("catalog:series-detail", kwargs={"slug": slug})
    link += "?" + urlencode({"series": spec.key}) + "#indicator-month-title"
    if spec.style == "month_start":
        link = reverse("catalog:territory-detail", kwargs={"slug": territory.slug})
        link += "?" + urlencode({"series": spec.key, "month": f"{year:04d}-{month:02d}"})
        link += "#passport-timeline"
    return {
        "template": "search/answers/_monthly.html",
        "item": item,
        "territory": territory,
        "year": reading.year,
        "period": period_text(spec.style, year, month),
        "value": value_text(spec, row["value"]),
        "unit": spec.unit,
        "link": link,
        "link_label": _("Помесячный ряд"),
    }


# --- Сравнение регионов ----------------------------------------------------------------------


def _compare(reading: Reading) -> dict[str, Any] | None:  # noqa: PLR0911 - варианты сравнения
    from apps.catalog.selectors import MAX_COMPARE
    from apps.warehouse.queries import featured_set

    codes = reading.codes
    if len(codes) > MAX_COMPARE:
        return None
    territories = _territories(codes)
    if len(territories) < len(codes):
        return None
    ordered = [territories[code] for code in codes]
    if reading.series:
        item = _item(reading.series[0])
        year, latest, rows = _comparison(item, codes, reading.year)
        if reading.year is not None and not any(year in values for values in rows.values()):
            return _missing(latest)
        if reading.first_year and year and reading.first_year > year:
            return _missing()
        first = reading.first_year or (
            year - reading.duration if year and reading.duration else None
        )
        breaks = _breaks(item.key, codes)
        lines = [
            {
                "territory": territory,
                "value": _number(item, rows[territory.code][year])
                if year is not None and year in rows[territory.code]
                else "",
                "year": year,
                "spark": _spark(rows[territory.code], breaks[territory.code], year, first)
                if year and year in rows[territory.code]
                else None,
            }
            for territory in ordered
        ]
        return {
            "template": "search/answers/_compare.html",
            "item": item,
            "lines": lines,
            "link": _url(
                "compare:index",
                series=item.key,
                territory=codes,
                year=year,
                **({"from": first, "to": year} if first else {}),
            ),
            "link_label": _("Динамика рядом"),
        }
    headline = [item for item in featured_set().series if item.headline][:COMPARE_HEADLINE]
    table: list[dict[str, Any]] = []
    alternatives: list[int] = []
    for item in headline:
        year, latest, rows = _comparison(item, codes, reading.year)
        if latest is not None:
            alternatives.append(latest)
        cells = [
            {
                "value": _number(item, values[year]) if year is not None and year in values else "",
                "year": year,
            }
            for values in rows.values()
        ]
        table.append({"item": item, "cells": cells})
    if reading.year is not None and not any(
        cell["value"] for row in table for cell in row["cells"]
    ):
        return _missing(max(alternatives, default=None))
    return {
        "template": "search/answers/_compare_table.html",
        "territories": ordered,
        "table": table,
        "link": _url("compare:index", territory=codes, year=reading.year),
        "link_label": _("Сравнить подробно"),
    }


def _comparison(
    item: Any, codes: list[str], wanted: int | None
) -> tuple[int | None, int | None, dict[str, dict[int, float]]]:
    """Значения по территориям и последний общий год."""
    from apps.warehouse.queries import series_timeline_multi

    timelines = series_timeline_multi(item.key, codes)
    values = {code: _values(timelines.get(code, [])) for code in codes}
    latest = max(set.intersection(*(set(rows) for rows in values.values())), default=None)
    return wanted if wanted is not None else latest, latest, values


# --- Как менялся показатель ------------------------------------------------------------------


def _trend(reading: Reading) -> dict[str, Any] | None:
    from apps.core.showcase import change_between

    item = _item(reading.series[0])
    code = reading.codes[0] if reading.codes else "RU"
    territory = _territories([code]).get(code)
    values = _values(_timeline(item.key, code))
    if territory is None:
        return None
    latest = max(values, default=None)
    last_year = reading.year if reading.year is not None else latest
    if last_year not in values:
        return _missing(latest) if reading.year is not None else None
    assert last_year is not None
    first_year = reading.first_year or (last_year - (reading.duration or TREND_YEARS))
    if first_year > last_year:
        return _missing()
    before = values.get(first_year)
    change, direction = change_between(item, values[last_year], before)
    breaks = [year for year in _breaks(item.key, [code])[code] if first_year < year <= last_year]
    return {
        "template": "search/answers/_trend.html",
        "item": item,
        "territory": territory,
        "is_country": code == "RU",
        "value": _number(item, values[last_year]),
        "year": last_year,
        "first_year": first_year,
        "change": change,
        "direction": direction,
        "since": first_year if before is not None else None,
        "start_missing": before is None and bool(reading.first_year or reading.duration),
        "start": first_year,
        "breaks": breaks,
        "spark": _spark(values, breaks, last_year, first_year),
        "link": _url(
            "compare:index",
            series=item.key,
            territory=[code],
            year=last_year,
            **{"from": first_year, "to": last_year},
        ),
        "link_label": _("Динамика полностью"),
    }


# --- Связь двух показателей -----------------------------------------------------------------


def _relation(reading: Reading) -> dict[str, Any] | None:
    from apps.analytics.core.correlation import correlate, scatter_points
    from apps.core.charts import scatter_option
    from apps.warehouse.queries import series_ranked_panel

    first, second = (_item(key) for key in reading.series[:2])
    panels = []
    for item in (first, second):
        by_year: dict[int, dict[str, float]] = {}
        for row in series_ranked_panel(item.key):
            if row["value"] is not None:
                by_year.setdefault(int(row["year"]), {})[row["territory_code"]] = row["value"]
        panels.append(by_year)
    common = sorted(set(panels[0]) & set(panels[1]), reverse=True)
    latest = next(
        (year for year in common if len(set(panels[0][year]) & set(panels[1][year])) >= MIN_PAIRS),
        None,
    )
    if reading.codes:
        return None
    year = reading.year if reading.year is not None else latest
    if year is None:
        return None
    if year not in common or len(set(panels[0][year]) & set(panels[1][year])) < MIN_PAIRS:
        return _missing(latest)
    codes = sorted(set(panels[0][year]) & set(panels[1][year]))
    territories = _territories(codes)
    x: list[float | None] = [panels[0][year][code] for code in codes]
    y: list[float | None] = [panels[1][year][code] for code in codes]
    result = correlate(x, y)
    if result.coefficient is None:
        return None
    labels = [territories[code].name if code in territories else code for code in codes]
    strength = abs(result.coefficient)
    return {
        "template": "search/answers/_relation.html",
        "first": first,
        "second": second,
        "year": year,
        "coefficient": f"{result.coefficient:+.2f}".replace(".", ",").replace("-", "−"),
        "strength": "weak" if strength < WEAK else ("moderate" if strength < STRONG else "strong"),
        "positive": result.coefficient > 0,
        "significant": result.p_value is not None and result.p_value < SIGNIFICANCE,
        "pairs": result.pairs,
        "chart": scatter_option(
            scatter_points(x, y, labels, codes),
            x_name=first.short_title,
            y_name=second.short_title,
            labels={code: territories[code].short_code for code in codes if code in territories},
        ),
        "link": _url("analytics:correlation", series=[first.key, second.key], year=year),
        "link_label": _("Связи показателей"),
    }


# --- Регион, термин, методика -----------------------------------------------------------------


def _region(reading: Reading) -> dict[str, Any] | None:
    from apps.catalog.brief import region_brief

    territory = _territories([reading.codes[0]]).get(reading.codes[0])
    if territory is None:
        return None
    brief = region_brief(territory, metrics=4, now=0)
    return {
        "template": "search/answers/_region.html",
        "brief": brief,
        "link": brief["href"],
        "link_label": _("Паспорт региона"),
    }


def _define(reading: Reading) -> dict[str, Any] | None:
    from apps.content.models import GlossaryTerm

    term = GlossaryTerm.objects.filter(slug=reading.target, is_published=True).first()
    if term is None:
        return None
    return {
        "template": "search/answers/_define.html",
        "term": term,
        "link": reverse("content:glossary") + f"#{term.anchor}",
        "link_label": _("В глоссарии"),
    }


def _method(reading: Reading) -> dict[str, Any] | None:
    from apps.content.models import MethodologySection

    section = MethodologySection.objects.filter(code=reading.target, is_published=True).first()
    if section is None:
        return None
    return {
        "template": "search/answers/_method.html",
        "section": section,
        "link": reverse("content:methodology") + f"#{section.anchor}",
        "link_label": _("Раздел методики"),
    }
