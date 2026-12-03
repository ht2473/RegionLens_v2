"""Календарные даты и месяцы в вопросах к помесячным рядам."""

from __future__ import annotations

import re

_MONTHS = (
    ("январь", "января", "январе", "january"),
    ("февраль", "февраля", "феврале", "february"),
    ("март", "марта", "марте", "march"),
    ("апрель", "апреля", "апреле", "april"),
    ("май", "мая", "мае", "may"),
    ("июнь", "июня", "июне", "june"),
    ("июль", "июля", "июле", "july"),
    ("август", "августа", "августе", "august"),
    ("сентябрь", "сентября", "сентябре", "september"),
    ("октябрь", "октября", "октябре", "october"),
    ("ноябрь", "ноября", "ноябре", "november"),
    ("декабрь", "декабря", "декабре", "december"),
)
_NAMES = {name: index for index, names in enumerate(_MONTHS, 1) for name in names}
_NAME = "|".join(_NAMES)
_DMY = re.compile(r"\b([0-9]{1,2})[./]([0-9]{1,2})[./]([0-9]{4})\b")
_ISO = re.compile(r"\b([0-9]{4})-([0-9]{2})-([0-9]{2})\b")
_NAMED = re.compile(
    rf"\b(?:([0-9]{{1,2}})\s+)?({_NAME})\s+([0-9]{{4}})\b"
    rf"|\b({_NAME})\s+([0-9]{{1,2}}),?\s+([0-9]{{4}})\b"
)


def calendar_period(text: str) -> tuple[int, int, int | None, str] | None:
    """Год, месяц, указанный день и название месяца в тексте."""
    if match := _DMY.search(text):
        day, month, year = map(int, match.groups())
        return year, month, day, ""
    if match := _ISO.search(text):
        year, month, day = map(int, match.groups())
        return year, month, day, ""
    if match := _NAMED.search(text):
        day_text, month_name, year_text, english_month, english_day, english_year = match.groups()
        name = month_name or english_month
        number = day_text or english_day
        return int(year_text or english_year), _NAMES[name], int(number) if number else None, name
    return None
