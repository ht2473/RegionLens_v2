"""Три среза паспорта на шкале мест среди регионов."""

from __future__ import annotations

from typing import Any

from django.utils.translation import get_language, gettext

from apps.catalog.passport import Position
from apps.core.templatetags.formatting import ru_number
from apps.warehouse.queries import ranking_table

# Продолжительность жизни, медианный доход, жилая площадь на человека.
PORTRAIT_KEYS = ("Y477110256:00", "Y477110209:00", "Y477110226:00")


def portrait(positions: dict[str, Position], code: str, metric: str, peer: str) -> dict[str, Any]:
    """Показывать доступные срезы за последний год каждого показателя."""
    from apps.core.showcase_pair import PAIR_KEYS

    # Миграционный прирост требует шкалы по обе стороны от нуля.
    choices = [positions[key] for key in PAIR_KEYS if key != "Y477110197:00" and key in positions]
    tabs = [positions[key] for key in PORTRAIT_KEYS if key in positions]
    if metric not in PORTRAIT_KEYS and any(p.series.key == metric for p in choices):
        tabs = [
            positions[key]
            for key in (PORTRAIT_KEYS[0], metric, PORTRAIT_KEYS[2])
            if key in positions
        ]
    if not tabs:
        return {}
    active = next((p for p in tabs if p.series.key == metric), tabs[0])
    series = active.series
    ascending = active.polarity == "negative"
    rows = ranking_table(series.key, active.year, ascending=ascending)
    if len(rows) <= 1 or not any(r["territory_code"] == code for r in rows):
        return {}
    # Все три показателя неотрицательны. Отсчёт высоты столбцов от нуля.
    peak = max(row["value"] for row in rows) or 1
    english = get_language() == "en"
    bars = [
        {
            "code": row["territory_code"],
            "name": row["name_en"] if english and row["name_en"] else row["name_ru"],
            "height": f"{row['value'] / peak:.4f}",
            "place": row["rank_asc" if ascending else "rank_desc"],
            "value": ru_number(row["value"], series.precision),
            "index": i,
        }
        for i, row in enumerate(rows)
    ]
    own = next(bar for bar in bars if bar["code"] == code)
    other = next((bar for bar in bars if bar["code"] == peer), own)
    return {
        "tabs": tabs,
        "metrics": choices,
        "unit": gettext("года") if series.key == PORTRAIT_KEYS[0] else series.unit_label,
        "active": active,
        "own": own,
        "other": other,
        "bars": bars,
        "choices": sorted(bars, key=lambda bar: bar["name"].casefold().replace("ё", "е")),
        "direction": gettext("Меньше значение — выше место")
        if ascending
        else gettext("Больше значение — выше место"),
    }
