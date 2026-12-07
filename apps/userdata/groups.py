"""
Свои группы регионов: создание, правка, удаление и итог группы по годам против остальных
регионов. В среднее входят территории со значением и положительным весом того же года.

Группа, как таблица и исследование, принадлежит учётной записи.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Any

from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet
from django.http import Http404, HttpRequest
from django.utils.translation import gettext as _

from .models import RegionGroup

# Групп у учётной записи не больше этого.
MAX_GROUPS = 30
TITLE_LENGTH = 120


class GroupError(Exception):
    """Группу не сохранить: пустая, без регионов, со всеми регионами или предел."""


def owned(request: HttpRequest) -> QuerySet[RegionGroup]:
    """Группы того, кто спрашивает; без входа их нет."""
    if not request.user.is_authenticated:
        return RegionGroup.objects.none()
    return RegionGroup.objects.filter(owner=request.user)


def own_or_404(request: HttpRequest, public_id: Any) -> RegionGroup:
    """Своя группа; чужая и несуществующая — 404."""
    group = owned(request).filter(public_id=public_id).first()
    if group is None:
        raise Http404
    return group


def save(
    request: HttpRequest, group: RegionGroup | None, title: str, codes: list[str]
) -> RegionGroup:
    """
    Создать или изменить группу: название и субъекты из справочника, хотя бы один и не все —
    иначе не с кем сравнивать.
    """
    from apps.catalog.models import Territory

    comparable = list(Territory.objects.comparable().values_list("code", flat=True))
    wanted = [code for code in dict.fromkeys(codes) if code in set(comparable)]
    name = " ".join((title or "").split())[:TITLE_LENGTH]
    if not name:
        raise GroupError(_("Назовите группу."))
    if not wanted:
        raise GroupError(_("Отметьте регионы группы."))
    if len(wanted) == len(comparable):
        raise GroupError(_("В группе все регионы — сравнивать её не с чем."))
    if group is None:
        if owned(request).count() >= MAX_GROUPS:
            raise GroupError(
                _("Групп уже %(count)s — это предел. Удалите ненужные.") % {"count": MAX_GROUPS}
            )
        if not request.user.is_authenticated:
            raise PermissionDenied
        group = RegionGroup(owner=request.user)
    group.title = name
    # Порядок показа — как в справочнике, а не порядок отметок.
    group.codes = [code for code in comparable if code in set(wanted)]
    group.save()
    return group


@dataclass(frozen=True, slots=True)
class Year:
    """Итог года: группы и остальных регионов, сколько регионов группы со значением."""

    year: int
    group: float | None
    rest: float | None
    members: int

    @property
    def share(self) -> float | None:
        """Доля группы среди регионов со значением; при нулевом итоге не определена."""
        if self.group is None or self.rest is None:
            return None
        whole = self.group + self.rest
        return self.group / whole * 100 if whole else None


def weight_options(key: str) -> dict[str, str]:
    """Аддитивные основания того же периода из доступной версии таблицы."""
    from . import semantics
    from .series import series_of, user_series

    item = user_series(key)
    if item is None or item.value_type != semantics.RELATIVE:
        return {}
    return {
        other.key: other.full_title
        for other in series_of(item.record.version)
        if other.key != key
        and semantics.is_additive(other.value_type)
        and other.record.period == item.record.period
    }


def totals(
    key: str, codes: list[str], *, is_sum: bool, median: bool = False, weight_key: str = ""
) -> list[Year]:
    """Сумма, медиана или среднее с положительными весами того же региона и года."""
    from apps.warehouse.queries import region_panel
    from apps.warehouse.queries.sources import population_table

    panel = region_panel(key)
    weights: dict[int, dict[str, float]] = {}
    if not is_sum and not median:
        if weight_key:
            weights = region_panel(weight_key)
        else:
            for code, years in population_table().items():
                for year, value in years.items():
                    weights.setdefault(year, {})[code] = value
    inside = set(codes)
    found = []
    for year in sorted(panel):
        values = panel[year]
        annual = weights.get(year, {})
        if not is_sum and not median:
            values = {code: value for code, value in values.items() if annual.get(code, 0) > 0}
        group = {code: value for code, value in values.items() if code in inside}
        rest = {code: value for code, value in values.items() if code not in inside}
        found.append(
            Year(
                year,
                _total(group, annual, is_sum, median),
                _total(rest, annual, is_sum, median),
                len(group),
            )
        )
    return found


def _total(
    values: dict[str, float], weights: dict[str, float], is_sum: bool, median: bool
) -> float | None:
    if not values:
        return None
    if is_sum:
        return sum(values.values())
    if median:
        return float(statistics.median(values.values()))
    return sum(value * weights[code] for code, value in values.items()) / sum(
        weights[code] for code in values
    )
