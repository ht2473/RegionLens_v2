"""Годовой удержанный НДФЛ по сводным отчётам формы 7-НДФЛ."""

from __future__ import annotations

import html
import re
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
from pyarrow import ArrowException

from . import network
from .base import PARSED_COLUMNS, Candidate, ParsedRelease
from .sheets import SheetFormatError, open_sheets, parse_cell
from .territories import region_codes_by_okato

code = "fns_ndfl"
title_ru = "Сводная отчётность ФНС по форме 7-НДФЛ"
title_en = "Federal Tax Service 7-NDFL summary reports"
publisher_ru = "ФНС России; обработка — «Если быть точным»"
publisher_en = "Federal Tax Service of Russia; processed by To Be Precise"
short_ru = "ФНС России, форма 7-НДФЛ"
short_en = "Federal Tax Service, Form 7-NDFL"
licence_ru = "Открытые данные ФНС; набор «Если быть точным» — CC BY 4.0"
licence_en = "Federal Tax Service open data; To Be Precise dataset — CC BY 4.0"
page_url = "https://tochno.st/datasets/ndfl"
check_every = timedelta(days=7)
parser_version = 1

_PARQUET = re.compile(r"data_7ndfl_\d+_v(\d{8})\.parquet$", re.I)
_BUNDLE = re.compile(r"data_ndfl_\d+_v(\d{8})_parquet\.zip$", re.I)
_CITY = re.compile(r"ndfl-spb-(\d{4})-(\d{4}-\d{2}-\d{2})\.zip$", re.I)
_CITY_SHEET = "Сводный по городу.xlsx"
_CITY_VALUE_COLUMN = 2
_CITY_URL = (
    "https://www.nalog.gov.ru/rn78/related_activities/statistics_and_analytics/forms/16446916/"
)
_FILTERS = [
    ("indicator_code", "==", "Y777000022"),
    ("indicator_unit", "==", "Рубль"),
    ("indicator_period", "==", "Значение показателя за год"),
    ("object_level", "in", ["Страна", "Субъект РФ"]),
    ("source", "==", "6-НДФЛ"),
    ("report_type", "==", "Свод"),
    ("tax_authority", "==", "Всего"),
    ("individual_type", "==", "CD"),
    ("income", "==", "CD"),
    ("deduction", "==", "CD"),
    ("tax_rate", "==", "Всего"),
]


def discover() -> list[Candidate]:
    """Последние версии файла 7-НДФЛ, опубликованные обработчиком."""
    text = html.unescape(network.page(page_url))
    urls = set(re.findall(r'https://[^\s"\'<>]+/data_7ndfl_\d+_v\d{8}\.parquet', text, re.I))
    candidates = [identify(url.rsplit("/", 1)[-1], url) for url in sorted(urls)]
    return sorted(candidates, key=lambda item: item.release_code, reverse=True)


def identify(file_name: str, url: str = "") -> Candidate:
    """Определить дату набора или сводки Петербурга по имени файла."""
    if match := _PARQUET.fullmatch(file_name) or _BUNDLE.fullmatch(file_name):
        published = date.fromisoformat(match[1])
        return Candidate(
            url or page_url,
            published.isoformat(),
            f"набор «Если быть точным» от {published:%d.%m.%Y}",
            published.year,
            published,
            file_name,
        )
    if match := _CITY.fullmatch(file_name):
        published = date.fromisoformat(match[2])
        return Candidate(
            url or _CITY_URL,
            f"spb-{match[1]}",
            f"сводный отчёт по Санкт-Петербургу от {published:%d.%m.%Y}",
            published.year,
            published,
            file_name,
        )
    raise ValueError(f"неизвестное имя файла 7-НДФЛ: {file_name}")


def parse(files: Path) -> ParsedRelease:
    """Взять сводные годовые значения без разреза по ставкам и инспекциям."""
    paths = [
        path for path in files.rglob("*") if _PARQUET.search(path.name) or path.name == _CITY_SHEET
    ]
    if len(paths) != 1:
        raise SheetFormatError("ожидается один файл сводных данных 7-НДФЛ")
    path = paths[0]
    if path.name == _CITY_SHEET:
        return _city(path)

    try:
        rows = pd.read_parquet(
            path,
            columns=["object_oktmo", "year", "indicator_value", "null_value_reason"],
            filters=_FILTERS,
        )
    except ArrowException as error:
        raise SheetFormatError(f"не удалось прочитать сводные данные 7-НДФЛ: {error}") from error
    codes = {**region_codes_by_okato(), "00000000": "RU"}
    rows["territory_code"] = rows["object_oktmo"].map(codes)
    rows["hidden"] = rows["indicator_value"].isna() & rows["null_value_reason"].eq("HD")
    values = rows[
        rows["territory_code"].notna() & (rows["indicator_value"].notna() | rows["hidden"])
    ].drop_duplicates(subset=["territory_code", "year", "indicator_value", "hidden"])
    keys = ["territory_code", "year"]
    counts = values.groupby(keys).size()
    conflicts = counts[counts > 1]
    values = values.drop_duplicates(subset=keys, keep=False)
    if values.empty:
        raise SheetFormatError("в файле нет сводных годовых значений 7-НДФЛ")
    return ParsedRelease(
        frame=_frame(values.rename(columns={"indicator_value": "value"})),
        report={"conflicts": [f"{territory}, {year}" for territory, year in conflicts.index]},
    )


def _city(path: Path) -> ParsedRelease:
    """Строка 1130 из годового свода по Санкт-Петербургу."""
    sheets = open_sheets(path)
    title = " ".join(str(cell) for row in sheets.get("Титульный лист", []) for cell in row)
    period = re.search(r"за (20\d{2}) год, исчисленных", title, re.I)
    title = title.casefold()
    if period is None or "санкт-петербург" not in title or "7-ндфл" not in title:
        raise SheetFormatError("не найдена годовая сводка 7-НДФЛ по Санкт-Петербургу")
    year = int(period[1])
    found = [
        row
        for row in sheets.get("Раздел I", [])
        if len(row) > _CITY_VALUE_COLUMN
        and str(row[1]) in {"1130", "1130.0"}
        and "удержанная" in str(row[0]).casefold()
    ]
    if len(found) != 1:
        raise SheetFormatError("в отчёте должна быть одна строка 1130")
    value, hidden = parse_cell(found[0][_CITY_VALUE_COLUMN])
    if value is None or hidden:
        raise SheetFormatError("в строке 1130 нет суммы удержанного налога")
    record = {"territory_code": "RU-SPE", "year": year, "value": value, "hidden": False}
    return ParsedRelease(_frame(pd.DataFrame([record])))


def _frame(rows: pd.DataFrame) -> pd.DataFrame:
    return rows.assign(
        measure="withheld",
        period_kind="annual",
        period=12,
        preliminary=False,
        value=rows["value"] / 1_000_000,
    )[list(PARSED_COLUMNS)]
