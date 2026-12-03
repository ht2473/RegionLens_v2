"""Отбор и адрес списка сохранённых работ."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlencode

from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from apps.core.search import normalize, terms

from .models import Favorite, SavedQuery
from .services import mark_name
from .tiles import KIND_INDICATOR, KIND_LABELS, KIND_TERRITORY

PAGE_SIZE = 24
QUERY_LIMIT = 120
PAGE_DIGITS = 4
SORTS = {"recent": _("Сначала недавние"), "title": _("По названию")}
REMOVED_PARAM = "removed"


def state_from(params: Mapping[str, str]) -> dict[str, str]:
    """Оставить допустимые параметры перечня."""
    kind = params.get("kind", "")
    sort = params.get("sort", "")
    page = params.get("page", "")
    values = {
        "kind": kind if kind in KIND_LABELS else "",
        "q": params.get("q", "").strip()[:QUERY_LIMIT],
        "sort": sort if sort in SORTS and sort != "recent" else "",
        "page": page if page.isascii() and page.isdigit() and len(page) <= PAGE_DIGITS else "",
    }
    return {key: value for key, value in values.items() if value}


def saved_url(params: Mapping[str, str], *, removed: bool = False) -> str:
    """Адрес перечня с текущими отбором, поиском и страницей."""
    state = state_from(params)
    if removed:
        state[REMOVED_PARAM] = "1"
    base = reverse("workspace:saved")
    return base + ("?" + urlencode(state) if state else "")


@dataclass(frozen=True, slots=True)
class Entry:
    """Сохранённая запись без расчёта миниатюры."""

    record: Favorite | SavedQuery
    kind: str
    title: str
    note: str
    moment: datetime


def entries(favorites: list[Favorite], queries: list[SavedQuery]) -> list[Entry]:
    """Собрать данные для поиска и сортировки."""
    return [
        *(
            Entry(
                item,
                KIND_TERRITORY if item.territory_id else KIND_INDICATOR,
                mark_name(item),
                item.note,
                item.updated_at,
            )
            for item in favorites
        ),
        *(
            Entry(
                item,
                item.target,
                item.title,
                item.description,
                item.last_opened_at or item.updated_at,
            )
            for item in queries
        ),
    ]


def select(rows: list[Entry], state: Mapping[str, str]) -> list[Entry]:
    """Найти слова в названии и пометке, затем упорядочить совпадения."""
    needles = terms(state.get("q", ""))

    def matches(row: Entry) -> bool:
        words = normalize(f"{row.title} {row.note}")
        return all(term in words for term in needles)

    filtered = [row for row in rows if matches(row)] if needles else rows.copy()
    if state.get("sort") == "title":
        filtered.sort(key=lambda row: normalize(row.title))
    else:
        filtered.sort(key=lambda row: row.moment, reverse=True)
    return filtered
