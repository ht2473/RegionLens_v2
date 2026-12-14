"""Фильтры шаблонов своих данных."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from django import template
from django.utils.html import format_html
from django.utils.safestring import SafeString
from django.utils.translation import get_language

from apps.userdata.naming import period_text

register = template.Library()
register.filter("period_text", period_text)

_CYRILLIC = re.compile(r"[А-Яа-яЁё]")


@register.filter
def source_lang(text: Any) -> str:
    """«ru», если текст таблицы пользователя по-русски, а страница — нет; иначе пусто."""
    if get_language() != "ru" and _CYRILLIC.search(str(text or "")):
        return "ru"
    return ""


@register.filter
def available_count(actions: Any) -> int:
    """Пунктов раздела окна без причины отказа — их число стоит у свёрнутого раздела."""
    return sum(1 for action in actions or () if not action.reason)


@register.filter
def has_key(items: Any, key: Any) -> bool:
    """Среди записей перечня (``{"key": …}``) есть выбранная — её группа раскрыта."""
    return bool(key) and any(item.get("key") == key for item in items or ())


@register.filter
def in_source_lang(text: Any) -> SafeString:
    """Текст таблицы внутри переводимой фразы: с ``lang="ru"`` на странице не по-русски."""
    lang = source_lang(text)
    if lang:
        return format_html('<span lang="{}">{}</span>', lang, text)
    return format_html("{}", text)


@register.filter
def is_number(text: Any) -> bool:
    """Клетка образца — число: такие выравниваются по правому краю."""
    from apps.userdata import cells

    return cells.parse(str(text or "")).status == cells.VALUE


@register.filter
def column_letters(table: Any) -> list[str]:
    """Буквы столбцов образца, как в электронной таблице: A … Z, AA …"""
    # Образец — у описания таблицы при приёме или в отчёте версии (словарь).
    sample = table.get("sample") if isinstance(table, Mapping) else getattr(table, "sample", None)
    width = max((len(row) for row in sample or []), default=0)
    letters = []
    for index in range(width):
        name = ""
        number = index + 1
        while number:
            number, rest = divmod(number - 1, 26)
            name = chr(ord("A") + rest) + name
        letters.append(name)
    return letters


@register.filter
def rows_text(table: Any) -> str:
    """Число строк таблицы: точное или «около»."""
    from apps.core.templatetags.formatting import ru_number

    rows = getattr(table, "rows", None)
    if rows is None:
        return ""
    if getattr(table, "rows_exact", False):
        return ru_number(rows, 0)
    rounded = round(rows, -3) if rows >= 10_000 else round(rows, -2)  # noqa: PLR2004
    return "≈" + ru_number(max(rounded, 1), 0)


@register.filter
def derived_label(code: Any) -> str:
    """Пересчёт ряда словами по его коду: «на 100 000 жителей», «Россия = 100»."""
    from apps.userdata.models import DatasetSeries

    try:
        return str(DatasetSeries.Derived(str(code)).label)
    except ValueError:
        return str(code)


@register.filter
def territory_name(code: Any) -> str:
    """Название территории справочника по коду на языке страницы."""
    from apps.userdata import matching

    reference = matching._reference()
    field = "name_en" if get_language() == "en" else "name_ru"
    records = [
        reference["country"],
        *reference["federal_districts"],
        *reference["regions"],
        *reference["aggregates"],
    ]
    return next((record[field] for record in records if record["code"] == code), str(code))


@register.simple_tag
def visibility(dataset: Any) -> str:
    """Кто видит таблицу: только владелец, владелец и читатели ссылки — или «по ссылке»."""
    from django.utils.translation import gettext

    from apps.userdata import scope, shares

    if not scope.owns(dataset):
        return gettext("открыто по закрытой ссылке")
    if dataset.owner_id is not None and shares.is_shared(dataset):
        return gettext("видно вам и по закрытой ссылке")
    return gettext("видно только вам")
