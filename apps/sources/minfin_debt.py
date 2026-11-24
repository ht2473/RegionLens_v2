"""Ежемесячные сведения Минфина о государственном долге субъектов."""

from __future__ import annotations

import html
import re
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urljoin

import pandas as pd

from . import network
from .base import PARSED_COLUMNS, Candidate, ParsedRelease
from .sheets import SheetFormatError, open_sheets, parse_cell
from .territories import normalize, region_codes, territory_code

code = "minfin_debt"
title_ru = "Государственный долг субъектов Российской Федерации"
title_en = "Government debt of the constituent entities of Russia"
publisher_ru = "Минфин России"
publisher_en = "Ministry of Finance of Russia"
short_ru = publisher_ru
short_en = publisher_en
licence_ru = "Официальная статистическая информация, открытый доступ"
licence_en = "Official statistics, open access"
page_url = "https://minfin.gov.ru/ru/perfomance/public_debt/subj/subdbt/"
check_every = timedelta(days=7)
collect_history = True
parser_version = 1

_NAME = re.compile(r"(?:minfin-debt-)?(\d{4}-\d{2}-01)\.xlsx$", re.I)
_CARD = re.compile(r'href="([^"]*subdbt\?id_(?:4|38)=[^"]+)"[^>]*>(.*?)</a>', re.S)
_FILE = re.compile(r'href="([^"]+/common/upload/[^"]+\.xlsx|/common/upload/[^"]+\.xlsx)"', re.I)
_DATE = re.compile(r"\bна 1 ([а-я]+) (20\d\d)\s+г\.", re.I)
_TOTAL_COLUMN = 6
_MONTHS = {
    name: month
    for month, name in enumerate(
        (
            "января",
            "февраля",
            "марта",
            "апреля",
            "мая",
            "июня",
            "июля",
            "августа",
            "сентября",
            "октября",
            "ноября",
            "декабря",
        ),
        start=1,
    )
}
_ALIASES = {
    "архангельская область": "RU-ARK",
    "тюменская область": "RU-TYU",
    "чувашская республика-чувашия": "RU-CU",
}
_OUTSIDE = frozenset(
    {
        "донецкая народная республика",
        "луганская народная республика",
        "запорожская область",
        "херсонская область",
    }
)


def _date(text: str) -> date | None:
    match = _DATE.search(text)
    if match is None or match[1].lower() not in _MONTHS:
        return None
    return date(int(match[2]), _MONTHS[match[1].lower()], 1)


def discover() -> list[Candidate]:
    """Найти последние месячные книги в каталоге Минфина."""
    cards: dict[date, str] = {}
    for href, title in _CARD.findall(network.page(page_url)):
        if (day := _date(html.unescape(title))) is not None:
            cards[day] = urljoin(page_url, html.unescape(href))
    candidates = []
    for day, card in sorted(cards.items(), reverse=True):
        if match := _FILE.search(network.page(card)):
            name = f"minfin-debt-{day.isoformat()}.xlsx"
            candidates.append(identify(name, urljoin(card, match[1])))
    return candidates


def identify(file_name: str, url: str = "") -> Candidate:
    """Определить дату среза по имени месячной книги."""
    match = _NAME.fullmatch(file_name)
    if match is None:
        raise ValueError("назовите файл Минфина minfin-debt-ГГГГ-ММ-01.xlsx")
    day = date.fromisoformat(match[1])
    return Candidate(
        url or page_url, day.isoformat(), f"на {day:%d.%m.%Y}", day.year, day, file_name
    )


def parse(files: Path) -> ParsedRelease:
    """Сумма долга субъекта в графе «всего», отдельно от долга муниципалитетов."""
    paths = list(files.rglob("*.xlsx"))
    if len(paths) != 1:
        raise SheetFormatError("ожидается одна месячная книга Минфина")
    sheets = open_sheets(paths[0])
    rows = sheets.get("Лист1", [])
    day = next((item for row in rows[:5] if row and (item := _date(str(row[0])))), None)
    match = _NAME.search(paths[0].name)
    if day is None or (match is not None and day.isoformat() != match[1]):
        raise SheetFormatError("дата таблицы Минфина не совпадает с датой выпуска")
    heading = next(
        (
            i
            for i, row in enumerate(rows[:10])
            if len(row) > _TOTAL_COLUMN
            and "государственного долга субъекта" in str(row[1]).casefold()
            and "тыс.руб" in re.sub(r"\s+", "", str(row[1]).casefold())
        ),
        None,
    )
    labels = rows[heading + 1 : heading + 2] if heading is not None else []
    if not labels or len(labels[0]) <= _TOTAL_COLUMN:
        raise SheetFormatError("не найдена шапка таблицы госдолга субъектов")
    if str(labels[0][_TOTAL_COLUMN]).strip().casefold() != "всего":
        raise SheetFormatError("не найдена графа общего госдолга субъекта в тысячах рублей")
    assert heading is not None
    known = region_codes()
    values: dict[str, tuple[float | None, bool]] = {}
    outside = 0
    for row in rows[heading + 2 :]:
        if len(row) <= _TOTAL_COLUMN or not row[0] or row[_TOTAL_COLUMN] in ("", None):
            continue
        label = str(row[0])
        name = normalize(label)
        if name in _OUTSIDE:
            outside += 1
            continue
        territory = territory_code(label, _ALIASES)
        if territory not in known:
            if name == "итого" or territory == "RU" or (territory and territory.startswith("FD-")):
                continue
            raise SheetFormatError(f"неизвестная территория Минфина: {label}")
        assert territory is not None
        if territory in values:
            raise SheetFormatError(f"повтор территории Минфина: {label}")
        value, hidden = parse_cell(row[_TOTAL_COLUMN], where=label)
        values[territory] = (None if value is None else value / 1_000_000, hidden)
    if missing := known - values.keys():
        names = ", ".join(sorted(missing))
        raise SheetFormatError(f"в книге Минфина отсутствуют субъекты: {names}")
    frame = pd.DataFrame(
        [
            ("debt", key, day.year, "month", day.month, value, hidden, False)
            for key, (value, hidden) in values.items()
        ],
        columns=list(PARSED_COLUMNS),
    )
    return ParsedRelease(frame, report={"date": day.isoformat(), "outside_reference": outside})
