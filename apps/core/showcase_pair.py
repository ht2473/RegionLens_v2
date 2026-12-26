"""Два региона на витрине. Значения, шкала и отметки разрывов готовятся на сервере."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from django.http import QueryDict
from django.utils.translation import gettext as _

from apps.catalog.models import Series, Territory
from apps.compare.panel import timeline_breaks
from apps.core.charts import timeline_option
from apps.core.templatetags.formatting import NBSP, ru_number
from apps.warehouse.queries import (
    COUNTRY_CODE,
    FeaturedSeries,
    featured_series,
    series_timeline_multi,
)

PAIR_KEYS = (
    "Y477110256:00",
    "Y477110378:00",
    "Y477110209:00",
    "Y477110395:00",
    "Y477110463:00",
    "Y477110418:00",
    "Y477110226:00",
    "Y477110380:00",
    "Y477110441:00",
    "Y477110197:00",
)


def pair_series() -> list[FeaturedSeries]:
    """Ряды для двух регионов, независимо от подборок карты и маршрутов."""
    items = {s.key: s for s in featured_series()}
    return [items[key] for key in PAIR_KEYS if key in items]


def comparison(params: QueryDict, choices: list[FeaturedSeries], preferred: str) -> dict[str, Any]:
    """Два разных субъекта, в том числе при ручном изменении адреса."""
    if not choices:
        return {}
    item = next((s for s in choices if s.key == params.get("metric")), choices[0])
    names = {t.code: t.name for t in Territory.objects.comparable()}
    if len(names) < 2:  # noqa: PLR2004
        return {}
    defaults = [preferred, "RU-TA", "RU-BA", *names]
    left = next(code for code in [params.get("left"), *defaults] if code and code in names)
    right = next(
        code for code in [params.get("right"), *defaults] if code and code != left and code in names
    )
    if params.get("swap"):
        left, right = right, left
    codes = [left, right]
    include_country = params.get("national", "1") != "0"
    series = Series.objects.filter(key=item.key).first()
    if series is None:
        return {}
    timeline = series_timeline_multi(item.key, [*codes, COUNTRY_CODE])
    periods = sorted({point["year"] for points in timeline.values() for point in points})
    if not periods:
        return {}
    years = list(range(periods[0], periods[-1] + 1))
    common = set.intersection(
        *(
            {point["year"] for point in timeline.get(code, []) if point["value"] is not None}
            for code in codes
        )
    )
    latest = max(common, default=periods[-1])
    year = next((y for y in periods if str(y) == params.get("period")), latest)
    breaks = timeline_breaks(series, codes, years)
    lines = []
    for code in [*codes, COUNTRY_CODE]:
        values = {point["year"]: point["value"] for point in timeline.get(code, [])}
        name = names.get(code, _("Россия"))
        lines.append(
            {
                "code": code,
                "name": name,
                "country": code == COUNTRY_CODE,
                "colour": "var(--accent-ink)" if code == left else "var(--atlas-ink)",
                "values": [values.get(y) for y in years],
                "break_indices": [
                    years.index(mark["year"])
                    for mark in breaks
                    if not mark["territory"] or mark["territory"] == name
                ],
            }
        )

    def label(value: float | None) -> str:
        return (
            f"{ru_number(value, item.precision)}{NBSP}{item.unit_label}"
            if value is not None
            else "—"
        )

    first, second, country = (line["values"][years.index(year)] for line in lines)
    difference = ""
    if first is not None and second is not None:
        gap = round(first, item.precision) - round(second, item.precision)
        unit = _("п. п.") if item.is_percentage else item.unit_label
        difference = f"{ru_number(abs(gap), item.precision)}{NBSP}{unit}"
    signed = item.key == "Y477110197:00"
    maximum = max(abs(first or 0), abs(second or 0))
    rows = []
    for key, code, value in (("left", left, first), ("right", right, second)):
        share = abs(value) / maximum if value is not None and maximum > 0 else None
        rows.append(
            {
                "key": key,
                "name": names[code],
                "code": code,
                "label": label(value),
                "negative": value is not None and value < 0,
                "share": f"{share:.6f}" if share is not None else "",
            }
        )
    marks = [
        {"year": mark["year"], "label": mark["kind"]} for mark in breaks if mark["year"] > years[0]
    ]
    return {
        "item": item,
        "rows": rows,
        "regions": sorted(names.items(), key=lambda row: row[1].casefold().replace("ё", "е")),
        "year": year,
        "years": periods,
        "signed": signed,
        "latest": latest,
        "unavailable": bool(params.get("period") and params["period"] != str(year)),
        "nominal": item.key in {"Y477110378:00", "Y477110209:00"},
        "codes": [*codes, COUNTRY_CODE] if include_country else codes,
        "difference": difference,
        "country": label(country) if include_country else "",
        "chart": timeline_option(
            years,
            lines if include_country else lines[:2],
            unit=item.unit_label,
            breaks=marks,
            year_mark=year,
            end_labels=False,
        ),
        "breaks": sorted({mark["year"] for mark in marks}),
        "query": urlencode({"series": item.key, "territory": codes, "year": year}, doseq=True),
    }
