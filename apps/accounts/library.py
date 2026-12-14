"""Личные материалы для раздела «Продолжить» в кабинете."""

from typing import Any
from uuid import UUID

from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Case, QuerySet, Value, When
from django.db.models.functions import Coalesce
from django.http import QueryDict
from django.utils.translation import gettext as _

from apps.core.search import search_q

from .models import User

PIN_LIMIT = 6


def _sources(user: User) -> dict[str, QuerySet[Any]]:
    from apps.workspace.selectors import saved_queries

    return {
        "view": saved_queries(user),
        "study": user.studies.all(),
        "dataset": user.datasets.select_related("current_version"),
    }


@transaction.atomic
def update_preferences(user: User, values: dict[str, Any]) -> None:
    """Смена оформления не снимает закрепления, в том числе из другой вкладки."""
    current = User.objects.select_for_update().get(pk=user.pk)
    current.preferences = {
        **values,
        **{k: v for k, v in current.preferences.items() if k == "pins"},
    }
    current.save(update_fields=["preferences"])


@transaction.atomic
def change_pin(user: User, key: str, *, pin: bool) -> str:
    """Проверить владельца и убрать устаревшие ссылки на удалённые работы."""
    current = User.objects.select_for_update().get(pk=user.pk)
    try:
        key = str(UUID(key))
    except ValueError:
        return _("Работа не найдена")
    keys = current.preferences.get("pins", [])
    owned = {
        str(public_id)
        for source in _sources(current).values()
        for public_id in source.filter(public_id__in=[*keys, key]).values_list(
            "public_id", flat=True
        )
    }
    if key not in owned:
        return _("Работа не найдена")
    pins = [item for item in keys if item in owned and item != key]
    if pin:
        if len(pins) >= PIN_LIMIT:
            return _("Закреплено уже шесть работ. Сначала открепите одну из них.")
        pins.insert(0, key)
    current.preferences["pins"] = pins
    current.save(update_fields=["preferences"])
    return ""


def library(user: User, params: QueryDict) -> dict[str, Any]:
    """Поиск по всем личным работам. Миниатюры строятся только для текущей страницы."""
    from apps.workspace.tiles import dataset_tile, query_tile, study_tile

    sources = _sources(user)
    builders = {"view": query_tile, "study": study_tile, "dataset": dataset_tile}
    kinds = {"view": _("Сохранённые виды"), "study": _("Исследования"), "dataset": _("Мои таблицы")}
    kind = params.get("kind", "")
    if kind not in sources:
        kind = ""
    query = params.get("q", "").strip()[:160]
    pins = user.preferences.get("pins", [])
    order = Case(
        *(When(public_id=key, then=Value(position)) for position, key in enumerate(pins)),
        default=Value(len(pins)),
    )
    selections = [
        source.filter(search_q(query, "title"))
        .order_by()
        .annotate(
            material=Value(code),
            pinned_order=order,
            moment=Coalesce("last_opened_at", "updated_at"),
        )
        .values_list("public_id", "material", "pinned_order", "moment")
        for code, source in sources.items()
        if not kind or code == kind
    ]
    combined = (
        selections[0].union(*selections[1:], all=True) if len(selections) > 1 else selections[0]
    )
    ordered = combined.order_by("pinned_order", "-moment", "public_id")
    page = Paginator(ordered, user.preferences.get("recent", 6)).get_page(params.get("page"))
    items = list(page.object_list)
    records = {
        str(record.public_id): record
        for code, source in sources.items()
        for record in source.filter(
            public_id__in=[pk for pk, group, *_rest in items if group == code]
        )
    }
    tiles = []
    for pk, group, *_rest in items:
        key = str(pk)
        if key in records:
            tile = builders[group](records[key])
            tile.dom_id = f"{group}-{key}"
            tile.work_key = key
            tile.pinned = key in pins
            tiles.append(tile)
    return {
        "continue_tiles": tiles,
        "works_page": page,
        "works_kinds": kinds,
        "works_query": query,
        "works_kind": kind,
        "has_studies": sources["study"].exists(),
        "has_tables": sources["dataset"].exists(),
    }
