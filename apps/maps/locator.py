"""
Карта-указатель паспорта: где находится регион.

В паспорте выделен один регион, в справочнике цвет обозначает округ.
"""

from __future__ import annotations

from typing import Any

from django.urls import reverse

from apps.catalog.models import Territory

from .boundaries import boundaries_available
from .cartogram import DEFINITION_PREFIX, build_map, layout

# Маркеры оформления: суша без данных и выбранный регион.
LAND = "--map-land"
FOCUS = "--map-focus"


def region_icon(code: str) -> dict[str, str] | None:
    """Рамка для повторного использования контура с карты в списке регионов."""
    plan = layout()
    if not plan or code not in plan.shapes:
        return None
    left, top, right, bottom = plan.shapes[code].box
    return {
        "reference": f"#{DEFINITION_PREFIX}-{code}",
        "box": f"{left:.3f} {top:.3f} {right - left:.3f} {bottom - top:.3f}",
    }


def locator_map(
    territory_code: str, *, colours: dict[str, str] | None = None
) -> dict[str, Any] | None:
    """Чертёж указателя для субъекта или ничего, если файла границ нет."""
    if not boundaries_available():
        return None
    colours = colours or {}
    rows = [
        {
            "code": territory.code,
            "name": territory.name,
            "abbreviation": territory.short_code,
            "href": reverse("catalog:territory-detail", kwargs={"slug": territory.slug}),
            "title": territory.name,
            "colour": FOCUS
            if territory.code == territory_code
            else colours.get(territory.code, LAND),
            "selected": territory.code == territory_code,
            "class_index": None,
            "mapped": None,
        }
        for territory in Territory.objects.comparable().only(
            "code", "slug", "name_ru", "name_en", "abbreviation", "display_order"
        )
    ]
    return build_map(rows, selected=[territory_code])
