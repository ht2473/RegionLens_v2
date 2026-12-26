"""Оговорки к сопоставлению годовых мест и к истории рейтинга."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from itertools import groupby, pairwise
from typing import Any

from django.utils.translation import gettext as _

from apps.catalog.constants import BreakKind
from apps.catalog.models import SeriesBreak
from apps.warehouse.queries.ranking import census_notes, rank_members
from apps.warehouse.routing import is_user_key

_CENSUS = re.compile(
    r"данные за (\d{4})[-‒–—](\d{4}) годы "
    r"(пересчитаны с учетом|публикуются без учета) итогов впн-2020"
)


def _mixed_years(rows: list[dict[str, Any]]) -> set[int]:
    """Учитывать только явно указанный период сноски, независимо от даты издания."""
    bases: dict[int, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for row in rows:
        year = row["year"]
        for start, end, basis in _CENSUS.findall(row["note"].lower().replace("ё", "е")):
            if int(start) <= year <= int(end):
                bases[year][row["territory_code"]].add(basis)
    return {
        year
        for year, regions in bases.items()
        if len({next(iter(v)) for v in regions.values() if len(v) == 1}) > 1
    }


def _ranges(years: list[int]) -> str:
    """Свернуть только последовательные годы."""
    parts = []
    for _key, entries in groupby(enumerate(years), key=lambda item: item[1] - item[0]):
        group = [str(year) for _, year in entries]
        parts.append(group[0] if len(group) == 1 else f"{group[0]}–{group[-1]}")
    return ", ".join(parts)


@dataclass(frozen=True)
class Notice:
    text: str
    marks: tuple[int, ...]
    cuts: tuple[int, ...]


@dataclass
class RankContext:
    members: dict[int, set[str]]
    changes: list[tuple[int, str, str, bool]]
    mixed: set[int]

    def notice(self, years: list[int]) -> Notice:
        """Для пары сравнить состав на концах, для графика — на каждом шаге."""
        years = sorted(set(years))
        notes = []
        marks = {b for a, b in pairwise(years) if self.members.get(a) != self.members.get(b)}
        if marks:
            notes.append(
                _("Изменился состав рейтинга (%(years)s).") % {"years": _ranges(sorted(marks))}
            )
        cuts = set()
        for year, label, code, split in self.changes:
            if not years or not years[0] < year <= years[-1]:
                continue
            if code and not any(code in self.members.get(y, set()) for y in years):
                continue
            marks.add(year)
            if split:
                cuts.add(year)
            notes.append(f"{year} — {label.rstrip('.')}.")
        mixed = sorted(self.mixed.intersection(years))
        if mixed:
            notes.append(
                _(
                    "%(years)s — в рейтинге есть оценки населения до и после "
                    "пересчёта по переписи 2020 года."
                )
                % {"years": _ranges(mixed)}
            )
        if notes:
            notes.append(_("Это могло повлиять на места."))
        return Notice(" ".join(dict.fromkeys(notes)), tuple(sorted(marks)), tuple(sorted(cuts)))


def rank_context(key: str) -> RankContext:
    """Учитывать состав участников отдельно от границ округов и итогов страны."""
    members = rank_members(key)
    if is_user_key(key):
        from apps.userdata.series import user_series

        series = user_series(key)
        breaks = series.breaks if series else []
        return RankContext(
            members,
            [(item["year"], item.get("note") or _("Смена методики"), "", True) for item in breaks],
            set(),
        )

    changes = []
    census = False
    for entry in (
        SeriesBreak.objects.filter(series__key=key)
        .select_related("territory")
        .order_by("year", "kind", "territory_id")
    ):
        territory = entry.territory
        if not territory and entry.kind == BreakKind.TERRITORY:
            continue
        label = str(entry.get_kind_display())
        recalculation = (
            entry.kind == BreakKind.COVERAGE
            and "ВПН-2020" in entry.description_ru
            and str(entry.year) in entry.description_ru
        )
        if recalculation:
            census = True
            label = _("учёт итогов переписи 2020 года")
        if territory:
            label += f" ({territory.name})"
        changes.append(
            (
                entry.year,
                label,
                territory.code if territory else "",
                not territory and not recalculation,
            )
        )
    return RankContext(members, changes, _mixed_years(census_notes(key)) if census else set())
