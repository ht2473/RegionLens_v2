"""
Распознавание таблицы: столбец территорий, шапка, форма, роли столбцов, периоды, разрезы
и вопросы к человеку.

Формы: длинная (регион, период, показатель, разрезы, значение — в своих столбцах), годы
или периоды в столбцах, показатели в столбцах (год — вопросом), перевёрнутая (регионы
в шапке, годы в строках). Решения человека приходят из рецепта и сильнее догадок.
"""

from __future__ import annotations

import datetime
import itertools
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import PurePosixPath
from typing import Any

from apps.sources import periods
from apps.sources.periods import Period, Stamp
from apps.sources.territories import district_members

from . import cells, matching
from .ingest import DOCUMENT_KINDS, TableInfo, cell_text
from .tables import Loaded

# Формы таблиц.
LONG = "long"
WIDE = "wide"
INDICATORS = "indicators"
TRANSPOSED = "transposed"
UNKNOWN = "unknown"

# Роли столбцов.
TERRITORY = "territory"
TERRITORY_CODE = "territory_code"
LEVEL = "level"
PERIOD = "period"
INDICATOR = "indicator"
INDICATOR_CODE = "indicator_code"
UNIT = "unit"
SLICE = "slice"
VALUE = "value"
MISSING_REASON = "missing_reason"
NOTE = "note"
SKIP = "skip"
ROLES = (
    TERRITORY,
    TERRITORY_CODE,
    LEVEL,
    PERIOD,
    INDICATOR,
    INDICATOR_CODE,
    UNIT,
    SLICE,
    VALUE,
    MISSING_REASON,
    NOTE,
    SKIP,
)

# Ответ человека «это не территория»: строка в набор не попадает.
NOT_TERRITORY = "none"
# Столбец территорий — тот, где узнаются хотя бы три субъекта.
MIN_REGIONS = 3
# Разрез — столбец с не слишком большим числом разных значений.
SLICE_DISTINCT = 300
# Имя столбца длиннее этого — название показателя, а не служебное имя.
HINT_LENGTH = 40
# Длинный текст в ячейках — примечание, а не разрез.
NOTE_LENGTH = 80
# Доля чисел, с которой столбец — значения.
NUMERIC_SHARE = 0.8
# Доля годов и периодов, с которой столбец — период.
PERIOD_SHARE = 0.9
# Рядов в наборе не больше этого; больше — отбор значений разрезов.
MAX_SERIES = 500
# У таблицы без разрезов ряды — её же столбцы показателей (открытые данные Минкультуры —
# до 600 столбцов): предел выше, сверх него — отметить лишние столбцы «пропустить».
MAX_COLUMN_SERIES = 2000
# Регион в нескольких строках с разными числами у половины регионов, но не меньше чем у пяти:
# в строках города или районы, или таблица из частей одна под другой. Спрашивается, что это.
# На корпусе 28.10.2026 между 20 и 79 % повторов не было ни одной таблицы.
REPEAT_SHARE = 0.5
REPEAT_MIN_REGIONS = 5
# Разрез, у которого столько значений встречаются у одного региона, — города или районы.
PLACE_SHARE = 0.9
# Ответы на вопрос о повторах: города и районы — карты нет, части таблицы — первое значение.
REPEATS_PLACES = "places"
REPEATS_FIRST = "first"
REPEATS_ANSWERS = (REPEATS_PLACES, REPEATS_FIRST)
# Столбец муниципальных образований рядом с регионами — подсказка, что в строках города.
_MUNICIPAL_HEADER = re.compile(r"октмо|муниципальн", re.IGNORECASE)
# Сколько самых частых значений столбца хватает для его профиля.
PROFILE_VALUES = 1500
# Строк начала таблицы достаточно, чтобы найти шапку и роли.
HEAD_ROWS = 400

# Подсказки по названиям столбцов на двух языках; сравниваются целые слова и части имён.
_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    # Группы показателей ЕБТ («indicator_section», «topic») — пояснение, а не показатель.
    (NOTE, ("indicator_section", "section", "раздел", "topic", "problem", "тема")),
    (MISSING_REASON, ("reason_na", "причина пропуска", "причина отсутствия")),
    (TERRITORY_CODE, ("oktmo", "okato", "октмо", "окато", "iso", "код региона", "region_code")),
    (LEVEL, ("object_level", "уровень", "level", "тип территории")),
    (INDICATOR_CODE, ("indicator_code", "код показателя", "measure_code")),
    (UNIT, ("indicator_unit", "единица", "ед. изм", "ед.изм", "unit")),
    (VALUE, ("indicator_value", "значение", "value", "величина")),
    (INDICATOR, ("indicator_name", "indicator", "показатель", "наименование показателя")),
    (PERIOD, ("year", "год", "период", "period", "дата", "date", "месяц", "month")),
    (
        TERRITORY,
        ("object_name", "регион", "субъект", "территори", "region", "subject", "territory"),
    ),
    (NOTE, ("comment", "примечание", "source", "источник", "описание", "note")),
)
_CODE_SUFFIX = re.compile(r"(_code|_id|code|код)$")
_TOTAL_VALUES = frozenset(
    {"всего", "итого", "оба пола", "все возрасты", "все", "total", "all", "both sexes", "both"}
)
_LEAD_IN = re.compile(r"^(в том числе|в т\.\s*ч\.|из них|включая|including|of which)\W*$", re.I)
_TITLE_SKIP = re.compile(r"^(к содержанию|продолжение|окончание|содержание)\W*$", re.I)
_UNIT_WORDS = re.compile(
    r"^(рубл|руб\.|тыс\.|млн|млрд|процент|в процентах|%|человек|чел\.|единиц|штук|тонн|"
    r"кв\. ?м|га\b|лет\b|на \d|в % к|в %|на 1 ?000|на 100 ?000|рублей)",
    re.I,
)
_YEAR_IN_TEXT = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")
# Дата слитно в имени файла: «01_03_Loans_corp_20260901».
_DATE_DIGITS = re.compile(r"(?<!\d)((?:19|20)\d{2})(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?!\d)")
_NAMED_POINT = re.compile(r"на\s+1\s+([а-я]+)\s+((?:19|20)\d{2})")
# «в 2023 г.», «за 2023 год», «в 2018 году», «в 2020 гг.»: слово «год» целиком, иначе
# от него в названии показателя остаётся «оду».
_NAMED_YEAR = re.compile(r"(?:в|за)\s+((?:19|20)\d{2})\s*г(?:од[уа]?|г\.?|\.)?")
_CODE_VALUE = re.compile(r"^\d{8}(\d{3})?(\.0)?$")
# Период в заголовке, подписи, имени листа или файла: «за I квартал 2023 года», «на 1 января
# 2024 г.», «январь–сентябрь 2025 года», «2023г - 1 квартал», «на 01.07.2026».
# «1 кв.» — квартал, «1 кв. м» — площадь.
_QUARTER_WORD = r"([IV]{1,3}|[1-4])\s*(?:-?(?:й|ый))?\s*кв(?:артал[а-я]*|\.(?!\s*м))"
_CONTEXT_QUARTER = re.compile(rf"{_QUARTER_WORD}\s+((?:19|20)\d{{2}})", re.IGNORECASE)
_CONTEXT_YEAR_QUARTER = re.compile(
    rf"((?:19|20)\d{{2}})\s*(?:г\.?|года?)?\s*[-–—,]?\s*{_QUARTER_WORD}", re.IGNORECASE
)
_CONTEXT_PHRASES = (
    re.compile(r"на\s+1\s+[а-я]+\s+(?:19|20)\d{2}(?:\s*г(?:ода?|\.)?)?", re.IGNORECASE),
    re.compile(r"[а-я]+\s*[-–—]\s*[а-я]+\s+(?:19|20)\d{2}(?:\s*г(?:ода?|\.)?)?", re.IGNORECASE),
)
_CONTEXT_DATE = re.compile(r"(?<!\d)(\d{1,2})\.(\d{2})\.((?:19|20)\d{2})(?!\d)")
_CONTEXT_HALF = re.compile(
    r"(I{1,2}|[12])\s*(?:-?е)?\s*полугоди[а-я]*\s+((?:19|20)\d{2})", re.IGNORECASE
)
# Перед периодом — база сравнения: «в % к январю–сентябрю 2023 г.», «против 2022 г.».
_COMPARED = re.compile(r"(?:\bк|\bпротив|\bот)[\s|]*$", re.IGNORECASE)
# В шапке — часть года: такой период по одному году из имени файла не угадать.
_PART_OF_YEAR = re.compile(
    r"полугоди|квартал|\bкв\.(?!\s*м)|январ|феврал|март|апрел|\bма[йяе]\b|июн|июл|август|"
    r"сентябр|октябр|ноябр|декабр|\bна\s+1\s",
    re.IGNORECASE,
)
# Справочный столбец («Справочно на 1 июля 2023 г.») — не показатель таблицы.
_REFERENCE = re.compile(r"справочн", re.IGNORECASE)
# Имя файла открытых данных (методические рекомендации, версии 3.0 и 4.0):
# «7708234640-healthregions-2021_data-20220624T1406-structure-20220624T1406.csv» — ИНН
# издателя, код набора и даты версий набора и структуры. Год данных в нём не записан: даты —
# версии, а цифры кода — что угодно («totalnotmarried16th2024th» — возраст 20–24 года).
_OPEN_DATA_NAME = re.compile(r"(?:^|[-_])data-\d{8}", re.IGNORECASE)
# Год числом, в том числе с пробелом между разрядами: «2025», «2 025», «2025,0».
_YEAR_NUMBER = re.compile(r"(?:1\s?9|2\s?0)\d{2}(?:[.,]0+)?")
# Откуда взят год таблицы без столбца с годом — подпись для человека.
YEAR_FROM_COLUMNS = "columns"
YEAR_FROM_TITLE = "title"
YEAR_FROM_HEADER = "header"
YEAR_FROM_CAPTION = "caption"
YEAR_FROM_SHEET = "sheet"
YEAR_FROM_FILE = "file"
# Шапка из Word: перенос слова («обрабаты- вающие») и знак сноски у слова («организаций4)»).
# Союз после дефиса — не перенос: «сельско- и лесохозяйственная»; месяц по любую сторону —
# тоже: «январь- май» — промежуток, а не слово.
_WRAPPED_WORD = re.compile(r"([а-яё]+)-\s+([а-яё]+)")
_MONTH = re.compile(
    r"(?:январ|феврал|март|апрел|ма[йяе]|июн|июл|август|сентябр|октябр|ноябр|декабр)"
)
_NOT_WRAPPED = frozenset({"и", "или", "а", "либо"})
# Знаки сносок подряд («организаций2);3)») снимаются вместе; перед скобкой пояснения
# остаётся пробел: «населения1)(на конец года)» → «населения (на конец года)».
_NOTE_MARK = re.compile(r"(?<=[а-яёa-z.])\d{1,2}\)(?:[;,]\s*\d{1,2}\))*(?P<bracket>\()?")
# «Продукция … - всего»: подпись итога, у частей «в том числе» она без «всего».
_TOTAL_WORD = re.compile(r"\s*[-–—]\s*всего\b|,\s*всего\b", re.IGNORECASE)
_FOOTNOTE_ROW = re.compile(r"^\s*[\W_]*(\d{1,2})(?:[)\.]\s*|\s+|(?=[^\d\s]))(\S.*)$", re.DOTALL)


@dataclass(slots=True)
class ColumnInfo:
    """Столбец таблицы: текст шапки, профиль ячеек и роль."""

    index: int
    header: str
    role: str = SKIP
    guessed: str = SKIP
    numeric: float = 0.0
    periods: float = 0.0
    regions: int = 0
    distinct: int = 0
    length: float = 0.0
    codes: float = 0.0
    # У столбца значений в широкой форме: год, период и группа шапки над ним.
    stamp: dict[str, Any] | None = None
    values: list[tuple[str, int]] = field(default_factory=list)


@dataclass(slots=True)
class TerritoryRow:
    """Строка таблицы с подписью территории (у листов Росстата и вставок)."""

    index: int
    label: str
    block: int = 0
    merged_from: tuple[int, ...] = ()
    # Строка разреза под регионом-заголовком: «Микро предприятия» под «Белгородской областью».
    part: str = ""


@dataclass(slots=True)
class Recognition:
    """Что понято в таблице и о чём нужно спросить."""

    form: str
    columns: list[ColumnInfo]
    header_rows: list[int]
    data_start: int
    title: str = ""
    territory_columns: list[int] = field(default_factory=list)
    rows: list[TerritoryRow] = field(default_factory=list)
    labels: dict[str, int] = field(default_factory=dict)
    territories: matching.ColumnMatch | None = None
    footnotes: dict[int, str] = field(default_factory=dict)
    year: int | None = None
    year_hint: int | None = None
    # Период года таблицы «показатели в столбцах» (ключ ``periods``), откуда взят год
    # (``YEAR_FROM_*``) и сам текст; ``year_auto`` — год подставлен без ответа человека.
    period: str = ""
    year_from: str = ""
    year_text: str = ""
    year_auto: bool = False
    periods: dict[str, Any] = field(default_factory=dict)
    slices: dict[int, dict[str, Any]] = field(default_factory=dict)
    series: int = 0
    indicators: list[str] = field(default_factory=list)
    text_cells: list[tuple[str, int]] = field(default_factory=list)
    text_cell_count: int = 0
    duplicates: list[dict[str, Any]] = field(default_factory=list)
    same_headers: list[dict[str, Any]] = field(default_factory=list)
    municipal: bool = False
    # Столбца субъектов нет, а федеральные округа есть: таблица по округам.
    districts: bool = False
    # Значения разреза строками под регионом-заголовком (в порядке таблицы).
    row_parts: list[str] = field(default_factory=list)
    # Регионы в нескольких строках с разными числами: сколько их, из скольких и подпись
    # столбца муниципальных образований, если он есть; ответ человека — ``repeats_answer``.
    repeats: dict[str, Any] | None = None
    repeats_answer: str = ""

    def role_of(self, role: str) -> list[ColumnInfo]:
        return [column for column in self.columns if column.role == role]

    @property
    def series_limit(self) -> int:
        """Предел рядов: с разрезами — отбор их значений, без разрезов — столбцы таблицы."""
        return MAX_SERIES if self.slices or self.row_parts else MAX_COLUMN_SERIES

    @property
    def too_many(self) -> bool:
        return self.series > self.series_limit

    @property
    def value_columns(self) -> list[ColumnInfo]:
        return self.role_of(VALUE)

    @property
    def can_focus_column(self) -> bool:
        """Один показатель без разрезов: в исходном листе у территории одна строка."""
        if (
            self.form != INDICATORS
            or not self.too_many
            or not self.rows
            or not self.territories
            or self.row_parts
            or len(self.territory_columns) != 1
        ):
            return False
        codes = self.territories.codes()
        places = [codes.get(row.label, row.label) for row in self.rows]
        return len(places) == len(set(places))

    @property
    def needs_repeats(self) -> bool:
        """Регионы повторяются, а человек не сказал, что в строках: его спрашивают."""
        return self.repeats is not None and self.repeats_answer not in REPEATS_ANSWERS

    @property
    def needs_year(self) -> bool:
        """Года нет ни в столбце, ни в шапке: его спрашивают."""
        return (
            self.form == INDICATORS
            and self.year is None
            and any(not column.stamp for column in self.value_columns)
        )


# --- Вход ----------------------------------------------------------------------------------------


def recognize(
    loaded: Loaded,
    table: TableInfo,
    recipe: Mapping[str, Any] | None = None,
    *,
    file_name: str = "",
    remembered: Mapping[str, str] | None = None,
) -> Recognition:
    """Распознать таблицу; ``recipe`` — решения человека поверх догадок."""
    recipe = recipe or {}
    rows = loaded.rows
    territory_columns = _territory_columns(loaded, recipe)
    if not territory_columns:
        transposed = _transposed(loaded)
        if transposed is not None:
            _apply_territory_choices(transposed, recipe)
            return transposed
        return Recognition(
            form=UNKNOWN,
            columns=_bare_columns(loaded),
            header_rows=[],
            data_start=0,
            districts=_by_districts(loaded),
        )
    main = territory_columns[0]
    data_start = _data_start(rows, main)
    header_rows, title_lines = _header(rows[:data_start], main)
    columns = _profile(loaded, data_start, header_rows, main)
    result = Recognition(
        form=UNKNOWN,
        columns=columns,
        header_rows=header_rows,
        data_start=data_start,
        title=_title(title_lines),
        territory_columns=territory_columns,
    )
    for index in territory_columns:
        columns[index].role = columns[index].guessed = TERRITORY
    _guess_form_and_roles(result)
    _rank_and_score(result)
    _apply_overrides(result, recipe)
    if result.form in {WIDE, INDICATORS}:
        _observation_months(result)
    if result.form == INDICATORS:
        result.year = recipe.get("year") or None
        _context_year(result, table, file_name)
    if result.form in {WIDE, INDICATORS} and loaded.complete:
        if not _subtitle_rows(result, rows):
            _sheet_rows(result, rows)
    else:
        result.labels = loaded.column_values(main, data_start)
    codes = _territory_codes(result, loaded)
    result.territories = matching.match_column(result.labels, codes=codes, remembered=remembered)
    if loaded.complete and len(territory_columns) == 1:
        _nested_from_inclusion(result.territories, rows[data_start:], main, recipe)
        _nested_from_values(result, rows, recipe)
    _apply_territory_choices(result, recipe)
    result.municipal = _looks_municipal(result)
    if not recipe.get("roles"):
        _places_are_not_slices(result, rows)
    _summarize_periods(result, loaded)
    _summarize_slices(result, loaded, recipe)
    _check_values(result, loaded)
    _find_duplicates(result, rows)
    _find_repeats(result)
    if result.repeats is not None:
        result.repeats_answer = str(recipe.get("repeats") or "")
    _find_same_headers(result)
    return result


# --- Территории и шапка --------------------------------------------------------------------------


def _territory_columns(loaded: Loaded, recipe: Mapping[str, Any]) -> list[int]:
    """Столбцы территорий: выбранные человеком или те, где узнаются субъекты."""
    roles = recipe.get("roles") or {}
    if roles:
        # Роли уже описаны человеком: столбец регионов, снятый им, не угадывается снова.
        return sorted(int(index) for index, role in roles.items() if role == TERRITORY)
    width = min(max((len(row) for row in loaded.rows), default=0), 200)
    scored = []
    for column in range(width):
        values = loaded.column_values(column)
        if not values or len(values) > SLICE_DISTINCT * 20:
            continue
        found = len(matching.subjects_in(values))
        codes = sum(1 for value in values if _CODE_VALUE.match(value)) / len(values)
        if found >= MIN_REGIONS and codes < PERIOD_SHARE:
            scored.append((found, column))
    if not scored:
        return []
    best = max(found for found, _column in scored)
    # Таблица «в две колонки»: в каждой половине — своя часть субъектов.
    return sorted(column for found, column in scored if found >= max(MIN_REGIONS, best // 4))


def _by_districts(loaded: Loaded) -> bool:
    """В каком-то столбце названы федеральные округа (не меньше трёх), а субъектов нет."""
    width = min(max((len(row) for row in loaded.rows), default=0), 200)
    return any(
        len(matching.districts_in(loaded.column_values(column))) >= MIN_REGIONS
        for column in range(width)
    )


def _data_start(rows: list[list[Any]], column: int) -> int:
    """
    Первая строка данных: с узнанной территорией или с подписью и числами под шапкой
    (строка страны бывает названа показателем: «Валовой региональный продукт по субъектам…»).
    """
    first = next(
        (
            index
            for index, row in enumerate(rows[:HEAD_ROWS])
            if column < len(row) and _is_territory(cell_text(row[column]).strip())
        ),
        None,
    )
    if first is None:
        return 1 if rows else 0
    for index in range(first):
        row = rows[index]
        label = cell_text(row[column]).strip() if column < len(row) else ""
        if label and _is_data_row(row, column):
            return index
    return first


def _is_territory(label: str) -> bool:
    found = matching.quick_match(label)
    return found.is_resolved or found.kind == matching.NESTED


def _is_data_row(row: list[Any], territory: int) -> bool:
    """В строке больше чисел, чем подписей, и числа — не годы шапки."""
    filled = [
        cell for index, cell in enumerate(row) if index != territory and cell_text(cell).strip()
    ]
    if not filled:
        return False
    numbers = [cell for cell in filled if cells.parse(cell).status == cells.VALUE]
    years = [cell for cell in numbers if _is_period(cell_text(cell))]
    return len(numbers) - len(years) >= max(1, len(filled) // 2)


def _header(rows: list[list[Any]], territory: int) -> tuple[list[int], list[str]]:
    """Строки шапки (есть подписи над столбцами данных) и строки заголовка над ней."""
    header: list[int] = []
    titles: list[str] = []
    for index, row in enumerate(rows):
        texts = [(column, cell_text(cell).strip()) for column, cell in enumerate(row)]
        filled = [(column, text) for column, text in texts if text]
        if not filled:
            continue
        others = [text for column, text in filled if column != territory]
        if (len(filled) == 1 and not header and (filled[0][0] <= territory or not others)) or (
            not header
            and len(filled) == 1
            and re.fullmatch(
                r"\(\s*(?:(?:тыс|млн|млрд)\.?\s*)?(?:рублей|руб\.|человек|тонн|штук|процентов|%)\s*\)",
                filled[0][1],
                re.I,
            )
        ):
            titles.append(filled[0][1])
        elif others:
            header.append(index)
        else:
            titles.append(filled[0][1])
    return header, titles


def _title(lines: list[str]) -> str:
    useful = [" ".join(line.split()) for line in lines if not _TITLE_SKIP.match(line.strip())]
    return " ".join(useful)[:300]


def _header_texts(
    rows: list[list[Any]], header_rows: list[int], has_values: list[bool], territory: int
) -> list[list[str]]:
    """
    Тексты шапки по столбцам: объединённая клетка хранит текст в первой клетке, он
    продлевается вправо (правила — в ``_spans_to``).
    """
    width = len(has_values)
    raw = [
        [
            cell_text(rows[index][column]).strip() if column < len(rows[index]) else ""
            for column in range(width)
        ]
        for index in header_rows
    ]
    moved = _shifted_headers(raw, has_values, territory)
    filled: list[list[str]] = []
    for level, texts in enumerate(raw):
        present = [column for column, text in enumerate(texts) if text]
        line = [""] * width
        if len(present) == 1 and _is_dated(texts[present[0]]):
            # Одна клетка с периодом под всей шапкой: «май 2026 г. - июль 2026 г.».
            line[present[0] :] = [texts[present[0]]] * (width - present[0])
            filled.append(line)
            continue
        current, start = "", 0
        for column in range(width):
            if column in moved:
                continue
            if texts[column]:
                current, start = texts[column], column
            elif current and not _spans_to(
                raw, filled, level, start=start, column=column, text=current
            ):
                current = ""
            line[column] = current
        filled.append(line)
    return [[line[column] for line in filled if line[column]] for column in range(width)]


def tidy_header(text: str) -> str:
    """Подпись шапки без переноса слова из Word и без знака сноски у слова."""

    def join(found: re.Match[str]) -> str:
        left, right = found.groups()
        if right in _NOT_WRAPPED or _MONTH.match(left) or _MONTH.match(right):
            return found.group(0)
        return left + right

    def drop_note(found: re.Match[str]) -> str:
        return " (" if found.group("bracket") else ""

    return _WRAPPED_WORD.sub(join, _NOTE_MARK.sub(drop_note, " ".join(text.split())))


def _named_parts(texts: list[list[str]]) -> list[list[str]]:
    """
    «В том числе» в шапке — не показатель: под общей подписью оно снимается, а над столбцом
    заменяется подписью итога слева без «всего» («Продукция сельского хозяйства - всего»
    и «в том числе | растениеводства» → «Продукция сельского хозяйства | растениеводства»).
    """
    named: list[list[str]] = []
    for column in texts:
        parts = [part for level, part in enumerate(column) if not (level and _LEAD_IN.match(part))]
        if len(parts) > 1 and _LEAD_IN.match(parts[0]):
            parent = next(
                (
                    previous[0]
                    for previous in reversed(named)
                    if previous and not _LEAD_IN.match(previous[0])
                ),
                "",
            )
            parts = [_TOTAL_WORD.sub("", parent), *parts[1:]] if parent else parts[1:]
        named.append(parts)
    return named


def _shifted_headers(raw: list[list[str]], has_values: list[bool], territory: int) -> set[int]:
    """
    Шапка, сдвинутая на столбец относительно чисел (таблицы из Word): подписи стоят над
    пустыми столбцами, числа — в соседних без подписи. Подписи переносятся к числам, если
    такие столбцы строго чередуются; служебные столбцы правее таблицы (подряд без подписи)
    не трогаются. Возвращает опустевшие столбцы.
    """
    kinds = []
    for column, filled in enumerate(has_values):
        titled = any(line[column] for line in raw)
        if column == territory or titled == filled:
            kinds.append("")
        else:
            kinds.append("values" if filled else "header")
    moved: set[int] = set()
    column = 0
    while column < len(kinds):
        end = column
        while end < len(kinds) and kinds[end]:
            end += 1
        run = list(range(column, end))
        alternating = all(kinds[a] != kinds[b] for a, b in itertools.pairwise(run))
        if run and len(run) % 2 == 0 and alternating:
            for first, second in zip(run[::2], run[1::2], strict=True):
                source, target = (first, second) if kinds[first] == "header" else (second, first)
                for line in raw:
                    line[target], line[source] = line[source], ""
                moved.add(source)
        column = end + 1
    return moved


def _spans_to(
    raw: list[list[str]], filled: list[list[str]], level: int, *, start: int, column: int, text: str
) -> bool:
    """
    Продлевается ли подпись строки шапки ``level`` из столбца ``start`` в ``column``.
    Не продлевается за границу группы строки выше и за последний столбец со своими подписями
    ниже (служебные столбцы правее таблицы шапки не получают). Подпись раздела под строкой
    лет («2020 2022 2020 2022», ниже «Всего» и «Земли») идёт до следующей подписи.
    """
    if level == len(raw) - 1 and periods.stamp(text) is not None:
        # Период нижней строки шапки — свой у каждого столбца.
        return False
    above = [line[column] for line in filled[:level]]
    if (
        any(above)
        and all(_is_dated(upper) for upper in above if upper)
        and all(_is_dated(line[start]) for line in filled[:level] if line[start])
        and periods.stamp(text) is None
    ):
        return True
    if any(line[column] for line in raw[:level]):
        return False
    if any(line[column] != line[start] for line in filled[:level]):
        return False
    below = raw[level + 1 :]
    return not any(line[start] for line in below) or any(line[column] for line in below)


def _is_dated(text: str) -> bool:
    """Подпись — период с годом: «2025 год», «май 2026 г. - июль 2026 г.»."""
    found = periods.stamp(text) or periods.stamp(_strip_note(text))
    return found is not None and found.year is not None


# --- Профиль столбцов -----------------------------------------------------------------------------


def _profile(
    loaded: Loaded, data_start: int, header_rows: list[int], territory: int
) -> list[ColumnInfo]:
    rows = loaded.rows
    width = max((len(row) for row in rows), default=0)
    all_values = [loaded.column_values(index, data_start) for index in range(width)]
    texts = (
        _header_texts(rows, header_rows, [bool(values) for values in all_values], territory)
        if header_rows
        else [[] for _ in range(width)]
    )
    texts = _named_parts([[tidy_header(text) for text in column] for column in texts])
    columns = []
    for index, values in enumerate(all_values):
        header = " | ".join(" ".join(text.split()) for text in texts[index])
        column = ColumnInfo(index=index, header=header)
        if values:
            _shares(column, values)
        column.distinct = (
            loaded.distinct.get(index, len(values)) if not loaded.complete else len(values)
        )
        column.values = sorted(values.items(), key=lambda item: (-item[1], item[0]))[:60]
        if index != territory and values and len(values) <= SLICE_DISTINCT * 20:
            column.regions = len(matching.subjects_in(values))
        columns.append(column)
    _align_leading_id(columns, territory)
    return columns


def _align_leading_id(columns: list[ColumnInfo], territory: int) -> None:
    """Сместить шапку, когда перед данными добавлен ID, а регион и период сдвинуты вместе."""
    if territory != 1 or len(columns) < 4:  # noqa: PLR2004 — ID, регион, период и значение
        return
    first, region, period = columns[:3]
    if (
        _hint(first.header) == TERRITORY
        and _hint(region.header) == PERIOD
        and period.periods >= PERIOD_SHARE
        and first.values
        and all(value.isdecimal() for value, _ in first.values)
    ):
        for index in range(len(columns) - 1, 0, -1):
            columns[index].header = columns[index - 1].header
        first.header = "ID"


def _shares(column: ColumnInfo, values: dict[str, int]) -> None:
    """Доли чисел, периодов и кодов по разным значениям столбца с учётом числа строк."""
    frequent = sorted(values.items(), key=lambda item: -item[1])[:PROFILE_VALUES]
    total = sum(count for _value, count in frequent)
    column.length = sum(len(value) * count for value, count in frequent) / total
    if column.length > NOTE_LENGTH:
        return
    style = cells.guess_style([value for value, _count in frequent])
    numeric = present = periods_found = codes = 0
    for value, count in frequent:
        status = cells.parse(value, style).status
        if status != cells.EMPTY:
            present += count
            numeric += count if status in cells.NUMERIC_STATUSES else 0
        periods_found += count if _is_period(value) else 0
        codes += count if _CODE_VALUE.match(value) else 0
    column.numeric = numeric / present if present else 0.0
    column.periods = periods_found / total
    column.codes = codes / total


@lru_cache(maxsize=65536)
def _is_period(value: str) -> bool:
    found = observation_stamp(value)
    return found is not None and found.year is not None


def _hint(header: str) -> str | None:
    """Роль по названию столбца."""
    name = header.lower().split(" | ")[-1].strip()
    # Подсказки — для коротких имён столбцов («year», «Регион», «Значение»); длинный заголовок
    # — название показателя, слова «в месяц» или «на конец года» в нём роли не задают.
    if not name or len(name) > HINT_LENGTH:
        return None
    for role, words in _HINTS:
        for word in words:
            # Английское имя столбца — целым словом, русское — с окончанием: «Регионы».
            tail = r"($|[\s_])" if word.isascii() else ""
            if name == word or re.search(rf"(^|[\s_]){re.escape(word)}{tail}", name):
                return role
    return None


# --- Форма и роли ---------------------------------------------------------------------------------


def _guess_form_and_roles(result: Recognition) -> None:
    columns = result.columns
    stamped = _header_periods(result)
    if stamped and _mostly_unstamped(result, stamped):
        # Показатели в столбцах, год в шапке — у части из них: такой столбец сохраняет свой
        # год, остальные получают год таблицы. Годами в столбцах таблица потеряла бы их.
        stamped = []
    period_columns = [
        column
        for column in columns
        if column.role != TERRITORY
        and column.periods >= PERIOD_SHARE
        and (column.numeric < 1.0 or _hint(column.header) == PERIOD)
    ]
    if stamped:
        result.form = WIDE
        for column in stamped:
            column.role = column.guessed = VALUE
    elif period_columns:
        result.form = LONG
        best = max(
            period_columns, key=lambda column: (_hint(column.header) == PERIOD, column.periods)
        )
        best.role = best.guessed = PERIOD
    for column in columns:
        if column.role in {TERRITORY, VALUE, PERIOD}:
            continue
        column.role = column.guessed = _role(column, result.form)
    numeric = [column for column in columns if column.role == VALUE]
    if numeric and result.form == UNKNOWN:
        result.form = INDICATORS
    elif result.form == LONG and len(numeric) > 1:
        _one_value_column(numeric)
    _codes_beside_names(columns)
    if result.form == WIDE:
        result.indicators = _wide_indicators(result)
    elif result.form == INDICATORS:
        _years_in_names(result)


def _mostly_unstamped(result: Recognition, stamped: list[ColumnInfo]) -> bool:
    """
    Годы в шапке — под названием показателя («Безработные | 2026 | 2025» — один показатель
    за два года), а числовых столбцов без разобранного года больше, чем таких показателей:
    «Заработная плата в июне 2026 | рублей», «Индекс цен в июле 2026» (сводка территориального
    органа). Годы над всей таблицей («2024 | 2025 | 2025 в % к 2024») — годы в столбцах, как
    были. Не в счёт столбцы без названия, коды, справочные, части года без года («I полугодие
    2026 г. | Справочно | I квартал» в сборниках Росстата по округам) и с годом не из годов
    таблицы («Налоговый потенциал … на 2027 год» рядом с «2023 г.» у Минфина): такой столбец
    получил бы год таблицы, а не свой.
    """
    groups = {str((column.stamp or {}).get("group") or "") for column in stamped}
    if "" in groups:
        return False
    years = {int((column.stamp or {})["year"]) for column in stamped}
    others = [
        column
        for column in result.columns
        if column.role != TERRITORY
        and column.stamp is None
        and column.numeric >= 0.5  # noqa: PLR2004
        and column.codes < 0.5  # noqa: PLR2004 — коды ОКТМО и ОКАТО не показатели
        and not _small_integers(column)
        and _names_indicator(column.header, years)
    ]
    # Столбцы, у которых шапки разнятся только годом («Налоговый потенциал … на 2025 год»,
    # «… на 2026 год»), — ряд одного показателя по годам, а не показатели без года: год
    # таблицы у них был бы чужим.
    unyeared = Counter(" ".join(_YEAR_NUMBER.sub(" ", column.header).split()) for column in others)
    others = [
        column
        for column in others
        if unyeared[" ".join(_YEAR_NUMBER.sub(" ", column.header).split())] == 1
    ]
    return len(others) > len(groups)


def _names_indicator(header: str, years: set[int]) -> bool:
    """
    Шапка без разобранного года называет показатель: не пустая, не справочная, не часть года
    без года, а годы в ней — из годов таблицы.
    """
    last = header.rsplit(" | ", maxsplit=1)[-1]
    if not header.strip() or _REFERENCE.search(header):
        return False
    if _PART_OF_YEAR.search(last) and not _YEAR_NUMBER.search(last):
        return False
    named = {int(re.sub(r"\D", "", found)[:4]) for found in _YEAR_NUMBER.findall(header)}
    return named <= years


def _one_value_column(numeric: list[ColumnInfo]) -> None:
    """Несколько числовых столбцов при столбце периода: «значение» — по названию."""
    named = [column for column in numeric if _hint(column.header) == VALUE]
    if len(named) != 1:
        return
    for column in numeric:
        if column is not named[0]:
            column.role = column.guessed = SLICE if _small_integers(column) else SKIP


def _years_in_names(result: Recognition) -> None:
    """
    Год в названии столбца показателя: «Численность населения на 1 января 2024 г.»,
    «Валовой региональный продукт в 2023 г.»; у остальных столбцов год спрашивается.
    """
    for column in result.value_columns:
        found = _NAMED_POINT.search(column.header) or _NAMED_YEAR.search(column.header)
        if found is None:
            continue
        if found.re is _NAMED_POINT:
            stamp = periods.stamp(f"на 1 {found.group(1)} {found.group(2)}")
        else:
            stamp = periods.stamp(found.group(1))
        if stamp is not None and stamp.year is not None:
            column.stamp = {
                "year": stamp.year,
                "period": stamp.period.key,
                "group": column.header,
                "notes": [],
            }


_MONTH_IN_COLUMN = re.compile(
    r"\b(на конец|в|за)\s+(январ[ьея]|феврал[ьея]|март[ае]?|апрел[ьея]|ма[йея]|"
    r"ию[нл][ьея]|август[ае]?|сентябр[ьея]|октябр[ьея]|ноябр[ьея]|декабр[ьея])"
    r"\b(?:\s+((?:19|20)\d{2})\b)?",
    re.I,
)


def _observation_months(result: Recognition) -> None:
    """Месяц наблюдения в названии и год в названии или дочерней ячейке шапки."""
    for column in result.value_columns:
        stamp = column.stamp or {}
        title = stamp.get("group") or column.header
        observation = re.split(
            r"\b(?:в\s+)?%\s+к\b|\bпо сравнению с\b", title, maxsplit=1, flags=re.I
        )[0]
        matches = list(_MONTH_IN_COLUMN.finditer(observation))
        if len(matches) != 1 or stamp.get("period", periods.ANNUAL.key) != periods.ANNUAL.key:
            continue
        match = matches[0]
        if re.match(r"\s*[–—-]", observation[match.end() :]):
            continue
        year = stamp.get("year") or match[3]
        month = periods.month_number(match[2])
        if not year or not month or (match[3] and int(year) != int(match[3])):
            continue
        kind = periods.MONTH_END if match[1].lower() == "на конец" else periods.MONTH
        column.stamp = {
            **stamp,
            "year": int(year),
            "period": Period(kind, month).key,
            "group": title,
            "notes": stamp.get("notes", []),
        }


def _header_periods(result: Recognition) -> list[ColumnInfo]:
    """Столбцы, в шапке которых год (с периодом или без): годы и периоды в столбцах."""
    found = []
    for column in result.columns:
        if column.role == TERRITORY or not column.header:
            continue
        stamp = _column_stamp(column.header)
        if stamp is not None and column.numeric >= 0.5:  # noqa: PLR2004
            column.stamp = stamp
            found.append(column)
    return found if len(found) >= 2 or (found and not _has_period_cells(result)) else []  # noqa: PLR2004


def _has_period_cells(result: Recognition) -> bool:
    return any(column.periods >= PERIOD_SHARE for column in result.columns)


def _column_stamp(header: str) -> dict[str, Any] | None:
    """
    Год, период и группа из текстов шапки столбца: «2016 год | январь», «year2011». Текст
    сразу после «к», «против», «от» — база сравнения, а не период: «В % к | июню 2025 г.».
    """
    year: int | None = None
    period: Period | None = None
    notes: list[int] = []
    group: list[str] = []
    previous = ""
    for text in header.split(" | "):
        compared = bool(_COMPARED.search(previous))
        previous = text
        found = (
            None if compared else observation_stamp(text) or observation_stamp(_strip_note(text))
        )
        if found is not None and (found.year is not None or period is None):
            if found.year is not None and year is None:
                year = found.year
                notes.extend(found.notes)
                if found.period != periods.ANNUAL:
                    period = found.period
            elif found.year is None and period is None:
                period = found.period
            else:
                group.append(text)
        else:
            group.append(text)
    if year is None:
        return None
    return {
        "year": year,
        "period": (period or periods.ANNUAL).key,
        "group": " | ".join(group),
        "notes": notes,
    }


def _strip_note(text: str) -> str:
    return re.sub(r"[\d¹²³⁴⁵⁶⁷⁸⁹*)\s]+$", "", text) if not text.strip().isdigit() else text


def _role(column: ColumnInfo, form: str) -> str:  # noqa: PLR0911 — таблица правил
    """Роль столбца по названию и профилю ячеек."""
    hint = _hint(column.header)
    # «Период конвергенции в 2018 году (лет)»: год в названии столбца чисел — значение за этот
    # год, а не столбец периода («Год» с ячейками 2018, 2019 остаётся периодом).
    if hint == PERIOD and column.periods < PERIOD_SHARE and _YEAR_IN_TEXT.search(column.header):
        hint = None
    if column.header.casefold().split(" | ")[-1] in {"id", "идентификатор", "№", "№ п/п"}:
        return SKIP
    if column.codes >= PERIOD_SHARE:
        return TERRITORY_CODE if hint in {TERRITORY_CODE, None} else SKIP
    if hint == TERRITORY_CODE:
        return TERRITORY_CODE
    if column.numeric >= NUMERIC_SHARE:
        # Числа — значения, кроме кодов и номеров: «Валовой региональный продукт» — значение,
        # хотя в названии есть «регион».
        if hint in {TERRITORY_CODE, INDICATOR_CODE} or _CODE_SUFFIX.search(column.header.lower()):
            return SKIP
        # Слово в названии отнимает у чисел роль значения, только если числа к нему подходят:
        # «Год» с 2023, «Месяц» с 1–12, «Уровень» с 1–3. «Количество карт на конец периода»
        # и «Уровень безработицы, %» — значения.
        if hint == PERIOD and (
            column.periods >= PERIOD_SHARE / 2 or _small_integers(column) or _years(column)
        ):
            return SKIP
        if hint == LEVEL and _small_integers(column):
            return SKIP
        return VALUE if form != WIDE else SKIP
    if hint in {MISSING_REASON, LEVEL, UNIT, INDICATOR, INDICATOR_CODE, NOTE}:
        return hint
    if column.length > NOTE_LENGTH:
        return NOTE
    if column.values and all(_UNIT_WORDS.match(value) for value, _count in column.values[:5]):
        return UNIT
    if 0 < column.distinct <= SLICE_DISTINCT:
        return SLICE if column.distinct > 1 else SKIP
    return SKIP


def _years(column: ColumnInfo) -> bool:
    """«2 025» с пробелом между разрядами — тоже год: так его пишет выгрузка СФР."""
    total = sum(count for _value, count in column.values)
    found = sum(count for value, count in column.values if _YEAR_NUMBER.fullmatch(value))
    return total > 0 and found >= total * PERIOD_SHARE / 2


def _small_integers(column: ColumnInfo) -> bool:
    """Возраст «0, 15, 50, 65» — значения разреза, а не показателя."""
    if not 1 < column.distinct <= SLICE_DISTINCT // 10 or _CODE_SUFFIX.search(
        column.header.lower()
    ):
        return False
    return all(re.fullmatch(r"\d{1,3}", value) for value, _count in column.values)


def _codes_beside_names(columns: list[ColumnInfo]) -> None:
    """«reason_code» рядом с «reason_name» — код того же разреза, разрезом он не считается."""
    names = {column.header.lower() for column in columns}
    for column in columns:
        header = column.header.lower()
        match = _CODE_SUFFIX.search(header)
        if column.role == SLICE and match:
            stem = header[: match.start()].rstrip("_ ")
            if {f"{stem}_name", f"{stem} name", f"{stem}name", f"наименование {stem}"} & names:
                column.role = column.guessed = SKIP


def _wide_indicators(result: Recognition) -> list[str]:
    """Показатели широкой таблицы: группы шапки над периодами или заголовок."""
    groups = list(
        dict.fromkeys(column.stamp["group"] for column in result.value_columns if column.stamp)
    )
    return [group or result.title for group in groups]


_RANK_COLUMN = re.compile(
    r"(?P<name>(?P<measure>рейтинговый балл|место|позиция|rank|ranking score)"
    r"(?: в рейтинге| по итогам)?)\s*[–—-]?\s*(?P<year>(?:19|20)\d{2})(?:\s*г\.?)?",
    re.IGNORECASE,
)


def _rank_and_score(result: Recognition) -> None:
    """Места и баллы со своими годами в шапке — два показателя рейтинга."""
    if result.form not in {WIDE, INDICATORS}:
        return
    columns = result.value_columns
    measures = []
    for column in columns:
        label = " ".join(column.header.replace("|", " ").split())
        measure = _RANK_COLUMN.fullmatch(label)
        if measure is None:
            return
        measures.append(measure)
    scores = [m["measure"].casefold() in {"рейтинговый балл", "ranking score"} for m in measures]
    if not any(scores) or all(scores):
        return
    result.form = INDICATORS
    result.indicators = []
    for column, measure in zip(columns, measures, strict=True):
        column.stamp = {
            "year": int(measure["year"]),
            "period": periods.ANNUAL.key,
            "group": measure["name"],
            "notes": [],
        }


def _apply_overrides(result: Recognition, recipe: Mapping[str, Any]) -> None:
    """Роли, выбранные человеком."""
    headers = recipe.get("headers") or {}
    guesses = recipe.get("guessed") or {}
    for raw_index, role in (recipe.get("roles") or {}).items():
        index = int(raw_index)
        if 0 <= index < len(result.columns) and role in ROLES:
            column = result.columns[index]
            if (
                raw_index in headers
                and headers[raw_index] != column.header
                and guesses.get(raw_index) == role
            ):
                continue
            column.role = role
    if recipe.get("form") in {LONG, WIDE, INDICATORS}:
        result.form = recipe["form"]


# --- Строки листов и вставок ----------------------------------------------------------------------


def _sheet_rows(result: Recognition, rows: list[list[Any]]) -> None:
    """
    Строки территорий листа: сноски под таблицей, вводные «в том числе», подписи,
    разорванные по строкам (у таблиц из Word значения бывают то на первой, то на второй).
    """
    value_indexes = [column.index for column in result.value_columns]
    blocks = _blocks(result)
    labels: Counter[str] = Counter()
    for block, (territory, values) in enumerate(blocks):
        pending: list[tuple[int, str]] = []
        in_notes = False
        for index in range(result.data_start, len(rows)):
            row = rows[index]
            label = " ".join(cell_text(row[territory]).split()) if territory < len(row) else ""
            has_values = any(
                column < len(row) and cell_text(row[column]).strip()
                for column in values or value_indexes
            )
            if not label:
                continue
            note = _FOOTNOTE_ROW.match(label)
            # Длинная сноска бывает с числами в строке: под таблицей стоят проверочные суммы.
            if in_notes or (
                note
                and (not has_values or len(label) >= NOTE_LENGTH)
                and not matching.quick_match(label).is_territory
            ):
                in_notes = True
                if note:
                    result.footnotes[int(note.group(1))] = " ".join(note.group(2).split())
                elif result.footnotes:
                    last = max(result.footnotes)
                    result.footnotes[last] += " " + label
                continue
            if _LEAD_IN.match(label):
                continue
            if not has_values and _continues_last(result, labels, block, index, label):
                continue
            pending.append((index, label))
            if not has_values:
                continue
            row_label, used = _join_pending(pending)
            for first_index, first_label in pending[: len(pending) - len(used)]:
                _add_row(result, labels, TerritoryRow(first_index, first_label, block))
            _add_row(
                result,
                labels,
                TerritoryRow(used[-1], row_label, block, tuple(used[:-1])),
                has_values=True,
            )
            pending = []
        for index, label in pending:
            _add_row(result, labels, TerritoryRow(index, label, block))
    result.labels = dict(labels)


def _subtitle_rows(result: Recognition, rows: list[list[Any]]) -> bool:
    """
    Регион — строка-заголовок без чисел, под ним строки разреза с числами («Всего», «Микро
    предприятия», «Малые предприятия» у ФТС): строки становятся разрезом своего региона.
    Узнаётся, только если у региона самого нет чисел, а подписи под ними повторяются
    не меньше чем у трёх регионов; иначе — обычный разбор листа.
    """
    if len(result.territory_columns) != 1:
        return False
    territory = result.territory_columns[0]
    value_indexes = [column.index for column in result.value_columns]
    heading = ""
    found: list[tuple[int, str, str]] = []
    for index in range(result.data_start, len(rows)):
        row = rows[index]
        label = " ".join(cell_text(row[territory]).split()) if territory < len(row) else ""
        if not label:
            continue
        match = matching.quick_match(label)
        has_values = any(
            column < len(row) and cell_text(row[column]).strip() for column in value_indexes
        )
        if not has_values:
            if match.is_territory or match.rule == "total":
                heading = label
            continue
        if match.is_territory:
            return False
        if heading:
            found.append((index, heading, label))
    counts = Counter(part for _index, _heading, part in found)
    parts = [part for part in dict.fromkeys(counts) if counts[part] >= MIN_REGIONS]
    headings = {heading for _index, heading, part in found if part in parts}
    if not parts or sum(matching.quick_match(item).is_territory for item in headings) < MIN_REGIONS:
        return False
    result.rows = [
        TerritoryRow(index, heading, part=part) for index, heading, part in found if part in parts
    ]
    result.labels = dict(Counter(row.label for row in result.rows))
    result.row_parts = parts
    return True


def _continues_last(
    result: Recognition, labels: Counter[str], block: int, index: int, label: str
) -> bool:
    """
    Окончание подписи строками ниже: «Ямало-Ненецкий автономный» со значениями и «округ»
    без них, «Ханты-Мансийский» и «автономный округ –», «Югра». Строка присоединяется, если
    вместе подпись узнаётся, а сама строка — обрывок или та же территория.
    """
    if not result.rows:
        return False
    last = result.rows[-1]
    if last.block != block or index - max((last.index, *last.merged_from)) > 2:  # noqa: PLR2004
        return False
    joined = f"{last.label} {label}"
    whole = matching.match(joined)
    if not (whole.is_resolved or whole.kind == matching.NESTED):
        return False
    alone = matching.quick_match(label)
    if alone.is_territory and alone.code != whole.code:
        return False
    before = matching.quick_match(last.label)
    if before.is_resolved and before.code != whole.code and alone.is_territory:
        return False
    labels[last.label] -= 1
    if not labels[last.label]:
        del labels[last.label]
    result.rows[-1] = TerritoryRow(last.index, joined, block, (*last.merged_from, index))
    labels[joined] += 1
    return True


def _blocks(result: Recognition) -> list[tuple[int, list[int]]]:
    """Половины таблицы «в две колонки»: столбец территорий и столбцы значений правее него."""
    territories = result.territory_columns
    value_indexes = [column.index for column in result.value_columns]
    if len(territories) == 1:
        return [(territories[0], value_indexes)]
    bounds = [*territories, 10**6]
    return [
        (start, [index for index in value_indexes if start < index < bounds[number + 1]])
        for number, start in enumerate(territories)
    ]


def _join_pending(pending: list[tuple[int, str]]) -> tuple[str, list[int]]:
    """Подпись строки со значениями вместе с обрывками над ней, если так узнаётся территория."""
    for start in range(len(pending)):
        part = pending[start:]
        label = " ".join(text for _index, text in part)
        found = matching.quick_match(label)
        if len(part) == 1 or found.is_resolved or found.kind == matching.NESTED:
            return label, [index for index, _text in part]
    return pending[-1][1], [pending[-1][0]]


def _add_row(
    result: Recognition, labels: Counter[str], row: TerritoryRow, *, has_values: bool = False
) -> None:
    # Подпись без значений и без территории — обрывок шапки или пояснение; строка
    # со значениями остаётся и с неузнанной подписью: о ней спросят.
    if not has_values and not matching.quick_match(row.label).is_territory:
        found = matching.match(row.label)
        if found.kind == matching.NONE:
            return
    result.rows.append(row)
    labels[row.label] += 1


def _territory_codes(result: Recognition, loaded: Loaded) -> dict[str, str]:
    """Код ОКАТО или ОКТМО у подписи — по строкам в памяти, если столбец кода есть."""
    code_columns = result.role_of(TERRITORY_CODE)
    if not code_columns or not loaded.complete:
        return {}
    territory = result.territory_columns[0]
    found: dict[str, str] = {}
    for row in loaded.rows[result.data_start :]:
        if territory < len(row) and code_columns[0].index < len(row):
            label = cell_text(row[territory]).strip()
            if label and label not in found:
                found[label] = cell_text(row[code_columns[0].index]).strip()
    return found


def _nested_from_inclusion(
    territories: matching.ColumnMatch,
    rows: list[list[Any]],
    column: int,
    recipe: Mapping[str, Any],
) -> None:
    """Уточнить состав области по следующей строке «в том числе Ненецкий АО»."""
    if not territories.nested:
        return
    labels = [" ".join(cell_text(row[column]).split()) if column < len(row) else "" for row in rows]
    for question in territories.nested.copy():
        # Одно упоминание округа не определяет охват области, в которой их два.
        members = matching.NESTED_MEMBERS[question.total_code]
        if len(members) != 1 or question.label in (recipe.get("nested") or {}):
            continue
        following = [
            labels[i + 1] if i + 1 < len(labels) else ""
            for i, label in enumerate(labels)
            if label == question.label
        ]
        if not following:
            continue
        for child in following:
            prefix = re.match(r"^в том числе[ :]+(.+)$", child, re.I)
            if not prefix or matching.quick_match(prefix[1]).code != members[0]:
                break
        else:
            territories.matches[question.label] = matching.Match(
                matching.EXACT, code=question.total_code, rule="nested"
            )
            for child in following:
                if child in territories.matches:
                    territories.matches[child] = matching.Match(
                        matching.EXACT, code=members[0], rule="nested"
                    )
            territories.nested.remove(question)


_DISTRICT_TOLERANCE = 1e-7
_COUNT_HEADER = re.compile(r"\b(?:количество|число|численность|площадь|number of|area)\b", re.I)
_RELATIVE_HEADER = re.compile(
    r"%|процент|на душу|на \d|средн|удельн|доля|per capita|per cent|average", re.I
)


def _nested_from_values(
    result: Recognition, rows: list[list[Any]], recipe: Mapping[str, Any]
) -> None:
    """Разрешить пустую строку или охват по полному окружному итогу счётной величины."""
    territories = result.territories
    if not territories or not territories.nested or result.row_parts or not result.value_columns:
        return
    by_label: dict[str, list[int]] = {}
    for item in result.rows:
        by_label.setdefault(item.label, []).append(item.index)
    if result.form == LONG:
        main = result.territory_columns[0]
        for index in range(result.data_start, len(rows)):
            if main < len(rows[index]):
                by_label.setdefault(cell_text(rows[index][main]).strip(), []).append(index)
    for question in territories.nested.copy():
        if question.label in (recipe.get("nested") or {}) or question.label in (
            recipe.get("territories") or {}
        ):
            continue
        indices = by_label.get(question.label, [])
        if not indices:
            continue
        if not any(
            c.index < len(rows[i]) and cell_text(rows[i][c.index]).strip()
            for i in indices
            for c in result.value_columns
        ):
            territories.matches[question.label] = matching.Match(matching.NONE, rule="nested")
        elif choice := _district_scope(question, territories, by_label, result, rows):
            territories.inferred_nested.append(replace(question, choice=choice))
            territories.matches[question.label] = matching.Match(
                matching.EXACT, code=choice, rule="nested"
            )
        else:
            continue
        territories.nested.remove(question)


def _district_scope(  # noqa: PLR0912 — проверки состава, периода и контрольных сумм
    question: matching.NestedQuestion,
    territories: matching.ColumnMatch,
    by_label: dict[str, list[int]],
    result: Recognition,
    rows: list[list[Any]],
) -> str:
    """Состав области, при котором сходятся все доступные окружные итоги."""
    if territories.code_conflicts or result.role_of(SLICE) or result.role_of(INDICATOR):
        return ""
    district, subjects = next(
        (item for item in district_members().items() if question.alone_code in item[1]),
        ("", frozenset()),
    )
    needed = subjects | {district}
    observed: dict[str, list[int]] = {}
    for label, code in (territories.codes() | {question.label: question.alone_code}).items():
        if code in needed:
            observed.setdefault(code, []).extend(by_label.get(label, []))
    if observed.keys() != needed or any(len(indices) != 1 for indices in observed.values()):
        return ""
    for dimension in result.role_of(PERIOD) + result.role_of(UNIT):
        contexts = {
            cell_text(rows[i][dimension.index]).strip() if dimension.index < len(rows[i]) else ""
            for (i,) in observed.values()
        }
        if len(contexts) != 1 or "" in contexts:
            return ""
    choices = {question.alone_code, question.total_code}
    for column in result.value_columns:
        if not _COUNT_HEADER.search(column.header) or _RELATIVE_HEADER.search(column.header):
            continue
        numbers = {}
        for code, (index,) in observed.items():
            raw = rows[index][column.index] if column.index < len(rows[index]) else None
            value = cells.parse(raw)
            if value.value is None or value.below_unit or value.percent or value.value < 0:
                break
            numbers[code] = value.value
        else:
            total = sum(numbers[code] for code in subjects)
            children = sum(numbers[code] for code in matching.NESTED_MEMBERS[question.total_code])
            if abs(total - numbers[district]) > _DISTRICT_TOLERANCE:
                choices.discard(question.alone_code)
            if (
                numbers[question.alone_code] < children
                or abs(total - children - numbers[district]) > _DISTRICT_TOLERANCE
            ):
                choices.discard(question.total_code)
    return choices.pop() if len(choices) == 1 else ""


def _apply_territory_choices(result: Recognition, recipe: Mapping[str, Any]) -> None:
    """Выбор человека для неузнанных подписей и вложенных областей."""
    if result.territories is None:
        return
    nested = recipe.get("nested") or {}
    confirmed = {
        question.label: nested[question.label]
        for question in result.territories.nested
        if nested.get(question.label) in {question.total_code, question.alone_code, NOT_TERRITORY}
    }
    choices = {**(recipe.get("territories") or {}), **confirmed}
    for label, code in choices.items():
        if label not in result.territories.matches:
            continue
        if code == matching.OUTSIDE:
            result.territories.matches[label] = matching.Match(
                matching.OUTSIDE, reason="chosen", rule="chosen"
            )
        elif code == NOT_TERRITORY:
            result.territories.matches[label] = matching.Match(matching.NONE, rule="chosen")
        else:
            result.territories.matches[label] = matching.Match(
                matching.EXACT, code=code, rule="chosen"
            )
    result.territories.answered_nested = [
        replace(item, choice=confirmed[item.label])
        for item in result.territories.nested
        if item.label in confirmed
    ]
    result.territories.nested = [
        item for item in result.territories.nested if item.label not in confirmed
    ]


def _looks_municipal(result: Recognition) -> bool:
    """Больше половины подписей — районы или города: таблица не по субъектам."""
    if result.territories is None or not result.labels:
        return False
    matches = result.territories.matches
    municipal = sum(1 for label in result.labels if matches[label].kind == matching.MUNICIPAL)
    resolved = sum(1 for label in result.labels if matches[label].is_resolved)
    return municipal > max(resolved, len(result.labels) // 2)


# --- Периоды, разрезы, значения -------------------------------------------------------------------


def _summarize_periods(result: Recognition, loaded: Loaded) -> None:
    stamps: list[tuple[int, Period]] = []
    for column in result.value_columns:
        if column.stamp:
            stamps.append((column.stamp["year"], Period.from_key(column.stamp["period"])))
    if result.form == INDICATORS and result.year:
        stamps.append((result.year, Period.from_key(result.period or periods.ANNUAL.key)))
    for column in result.role_of(PERIOD):
        for value in loaded.column_values(column.index, result.data_start):
            found = observation_stamp(value)
            if found is not None and found.year is not None:
                stamps.append((found.year, found.period))
    if not stamps:
        result.periods = {}
        return
    kinds = Counter(period.key for _year, period in stamps)
    years = [year for year, _period in stamps]
    result.periods = {
        "first": min(years),
        "last": max(years),
        "kinds": dict(sorted(kinds.items())),
        "count": len(set(stamps)),
    }


def _summarize_slices(result: Recognition, loaded: Loaded, recipe: Mapping[str, Any]) -> None:
    """Значения разрезов с числом строк; отбор — из рецепта или по умолчанию."""
    chosen = recipe.get("slices") or {}
    indicator_count = _indicator_count(result, loaded)
    total = indicator_count * max(len(result.periods.get("kinds", {})), 1)
    defaults: dict[int, list[str]] = {}
    for column in result.role_of(SLICE):
        values = loaded.column_values(column.index, result.data_start)
        result.slices[column.index] = {"header": column.header, "values": values}
        defaults[column.index] = sorted(values)
    product = total
    for selected in defaults.values():
        product *= max(len(selected), 1)
    if product > MAX_SERIES:
        for index, selected in defaults.items():
            totals = [value for value in selected if is_total(value, selected)]
            if totals:
                defaults[index] = totals[:1]
    for index, info in result.slices.items():
        picked = chosen.get(str(index))
        info["default"] = defaults[index]
        info["selected"] = (
            [value for value in picked if value in info["values"]] if picked else defaults[index]
        )
    series = total * max(len(result.row_parts), 1)
    for info in result.slices.values():
        series *= max(len(info["selected"]), 1)
    result.series = series


def _indicator_count(result: Recognition, loaded: Loaded) -> int:
    indicator = result.role_of(INDICATOR) or result.role_of(INDICATOR_CODE)
    named = len(loaded.column_values(indicator[0].index, result.data_start)) if indicator else 1
    if result.form == WIDE:
        return max(named * len(result.indicators), 1)
    return max(named if indicator else len(result.value_columns), 1)


def is_total(value: str, siblings: Iterable[str]) -> bool:
    """Значение разреза — итог по нему: «Всего», «Оба пола», «T» у типа поселения ЕБТ."""
    text = value.strip().lower()
    if text in _TOTAL_VALUES:
        return True
    # Тип поселения ЕБТ: U — города, R — село, T — всего.
    return text == "t" and {item.strip().lower() for item in siblings} == {"u", "r", "t"}


def _check_values(result: Recognition, loaded: Loaded) -> None:
    """Ячейки значений, в которых не число и не знак пропуска."""
    texts: Counter[str] = Counter()
    for column in result.value_columns:
        values = loaded.column_values(column.index, result.data_start)
        style = cells.guess_style(list(values)[:2000])
        for value, count in values.items():
            if cells.parse(value, style).status == cells.TEXT:
                texts[value] += count
    result.text_cell_count = sum(texts.values())
    result.text_cells = texts.most_common(10)


def _context_year(result: Recognition, table: TableInfo, file_name: str) -> None:
    """
    Год и период таблицы «показатели в столбцах» без столбца с годом: из столбцов с годом,
    заголовка, шапки, подписи таблицы в документе, имени листа, имени файла — по порядку.
    Ответа человека нет — год подставляется сам (``year_auto``) и виден с источником на
    шагах. Год только из столбцов или имени файла при части года в шапке («I полугодие»,
    «январь–сентябрь») не подставляется: период не угадать — спрашивается, как раньше.
    Шапка читается по столбцам, как человек: «В % к | I кварталу 2025 г.» — база сравнения;
    по строкам «к» и «I кварталу 2025» разошлись бы и база сошла бы за год таблицы.
    """
    header = " | ".join(column.header for column in result.columns if column.header)
    named = Counter(column.stamp["year"] for column in result.value_columns if column.stamp)
    found: tuple[Stamp, str, str] | None = None
    if named and not (table.period_context and result.needs_year):
        year = named.most_common(1)[0][0]
        found = (Stamp(year, periods.ANNUAL), YEAR_FROM_COLUMNS, "")
    else:
        # Подпись — только у таблиц документа: у листа и файла имя — это лист или файл.
        caption = table.name if table.kind in DOCUMENT_KINDS else ""
        stem = PurePosixPath(table.member or file_name).stem
        sources = (
            (YEAR_FROM_TITLE, result.title),
            (YEAR_FROM_HEADER, header),
            (YEAR_FROM_CAPTION, table.period_context),
            (YEAR_FROM_CAPTION, caption),
            (YEAR_FROM_SHEET, table.sheet),
            (YEAR_FROM_FILE, "" if _OPEN_DATA_NAME.search(stem) else stem),
        )
        for source, text in sources:
            stamp = context_stamp(text or "", whole_year=source != YEAR_FROM_HEADER)
            if stamp is not None:
                found = (stamp, source, " ".join((text or "").split())[:120])
                break
    if found is None:
        return
    stamp, result.year_from, result.year_text = found
    result.year_hint = stamp.year
    result.period = stamp.period.key
    unsure = (
        result.year_from in {YEAR_FROM_COLUMNS, YEAR_FROM_FILE}
        and stamp.period == periods.ANNUAL
        and _PART_OF_YEAR.search(header)
    )
    if result.year is None and result.needs_year and not unsure:
        result.year = stamp.year
        result.year_auto = True


_SCHOOL_INTERVAL = re.compile(
    r"(?<!\d)((?:19|20)\d{2})\s*[/–—-]\s*((?:19|20)\d{2})\s+учебн\w*\s+год\w*",
    re.I,
)


def observation_stamp(value: Any) -> Stamp | None:
    """Для явно названного учебного года индексом служит год его окончания."""
    if (
        isinstance(value, str)
        and (match := _SCHOOL_INTERVAL.fullmatch(value.strip()))
        and int(match[2]) == int(match[1]) + 1
    ):
        return Stamp(int(match[2]), Period(periods.SCHOOL))
    return periods.stamp(value)


def context_stamp(text: str, *, whole_year: bool = True) -> Stamp | None:  # noqa: PLR0911, PLR0912 — по ветви на запись периода
    """
    Период с годом в свободном тексте; база сравнения («в % к январю 2023») не период.
    Нет периода — год как годовой (``whole_year``; в шапке таблицы год без периода — часто
    год другого столбца, его не берут); нет года — ``None``.
    """
    school = _SCHOOL_INTERVAL.search(text)
    if school and not _compared(text, school):
        return observation_stamp(school[0])
    found = periods.stamp(text)
    if found is not None and found.year is not None:
        return found
    for match in _CONTEXT_QUARTER.finditer(text):
        if not _compared(text, match):
            return Stamp(int(match.group(2)), Period(periods.QUARTER, _quarter(match.group(1))))
    for match in _CONTEXT_YEAR_QUARTER.finditer(text):
        if not _compared(text, match):
            return Stamp(int(match.group(1)), Period(periods.QUARTER, _quarter(match.group(2))))
    for match in _CONTEXT_HALF.finditer(text):
        if not _compared(text, match):
            return Stamp(int(match.group(2)), Period(periods.HALF, _quarter(match.group(1))))
    text = re.sub(r"(?<=ма)е\b", "й", text, flags=re.I)
    for pattern in _CONTEXT_PHRASES:
        for match in pattern.finditer(text):
            found = periods.stamp(match.group(0))
            if found is not None and found.year is not None and not _compared(text, match):
                return found
    for match in _CONTEXT_DATE.finditer(text):
        if _compared(text, match):
            continue
        try:
            date = datetime.date(int(match[3]), int(match[2]), int(match[1]))
        except ValueError:
            return None
        found = periods.stamp(date)
        if found is not None:
            return found
    if not whole_year:
        return None
    observation = re.split(
        r"\bв\s+%\s+к\b|\bпо сравнению с\b|\bпротив\b", text, maxsplit=1, flags=re.I
    )[0]
    years = set(_YEAR_IN_TEXT.findall(observation) or _DATE_DIGITS.findall(observation))
    return Stamp(int(years.pop()), periods.ANNUAL) if len(years) == 1 else None


def _compared(text: str, match: re.Match[str]) -> bool:
    """Найденный период — база сравнения: перед ним «к», «против», «от»."""
    return bool(_COMPARED.search(text[max(0, match.start() - 16) : match.start()]))


def _quarter(raw: str) -> int:
    return periods.ROMAN.get(raw.lower()) or int(raw)


def _find_duplicates(result: Recognition, rows: list[list[Any]]) -> None:
    """Одна территория дважды в листе с разными числами в одной клетке."""
    if result.territories is None or result.form not in {WIDE, INDICATORS}:
        return
    codes = result.territories.codes()
    # Строки различают показатель, единица и разрезы, если они в своих столбцах.
    keys = [
        column.index
        for column in result.columns
        if column.role in {INDICATOR, INDICATOR_CODE, UNIT, SLICE}
    ]
    # У таблицы «в две колонки» строка читает только столбцы своей половины;
    # одинаковые столбцы половин сравниваются по шапке.
    headers = {column.index: column.header for column in result.value_columns}
    halves = [values for _territory, values in _blocks(result)]
    seen: dict[tuple[Any, ...], tuple[str, int]] = {}
    for row in result.rows:
        code = codes.get(row.label)
        if code is None:
            continue
        line = rows[row.index]
        distinct = tuple(cell_text(line[index]) if index < len(line) else "" for index in keys)
        for column in result.value_columns:
            if column.index >= len(line) or column.index not in halves[row.block]:
                continue
            raw = cell_text(line[column.index]).strip()
            # Прочерк в одной строке и число в другой — строки дополняют друг друга
            # (Бурятия до 2018 года в Сибирском округе, после — в Дальневосточном).
            parsed = cells.parse(raw)
            if parsed.status != cells.VALUE:
                continue
            key = (code, headers[column.index], row.part, *distinct)
            if (
                key in seen
                and seen[key][1] != row.index
                and cells.parse(seen[key][0]).value != parsed.value
            ):
                result.duplicates.append(
                    {
                        "code": code,
                        "column": column.header,
                        "rows": [seen[key][1] + 1, row.index + 1],
                        "values": [seen[key][0], raw],
                    }
                )
            seen.setdefault(key, (raw, row.index))


def _places_are_not_slices(result: Recognition, rows: list[list[Any]]) -> None:
    """
    Разрез, каждое значение которого встречается у одного региона, — города или районы
    внутри регионов («Белгородская область» и «Губкин», «Старый Оскол»), а не разрез вроде
    пола или отрасли. Столбец пропускается: повторы регионов спросит ``_find_repeats``.
    """
    if result.territories is None or result.form not in {WIDE, INDICATORS}:
        return
    codes = result.territories.codes()
    for column in result.role_of(SLICE):
        if column.guessed != SLICE:
            continue
        owners: dict[str, set[str]] = defaultdict(set)
        places: dict[str, set[str]] = defaultdict(set)
        for row in result.rows:
            code = codes.get(row.label)
            line = rows[row.index]
            value = cell_text(line[column.index]).strip() if column.index < len(line) else ""
            if code and value:
                owners[value].add(code)
                places[code].add(value)
        if not owners:
            continue
        alone = sum(1 for regions in owners.values() if len(regions) == 1)
        several = sum(1 for values in places.values() if len(values) > 1)
        if alone >= len(owners) * PLACE_SHARE and several >= max(
            REPEAT_MIN_REGIONS, len(places) * REPEAT_SHARE
        ):
            column.role = column.guessed = SKIP


def _find_repeats(result: Recognition) -> None:
    """
    Половина регионов в нескольких строках с разными числами: моногорода ЕМИСС под своим
    регионом или таблица из частей («зерновые», ниже «подсолнечник»). Карта взяла бы первое.
    """
    if result.territories is None:
        return
    regions = {code for code in result.territories.codes().values() if code}
    repeated = {item["code"] for item in result.duplicates}
    if len(repeated) < max(REPEAT_MIN_REGIONS, len(regions) * REPEAT_SHARE):
        return
    municipal = next(
        (
            column.header.split(" | ")[-1]
            for column in result.columns
            if column.role != TERRITORY and _MUNICIPAL_HEADER.search(column.header)
        ),
        "",
    )
    result.repeats = {"regions": len(repeated), "total": len(regions), "municipal": municipal}


def _find_same_headers(result: Recognition) -> None:
    """Столбцы одной половины таблицы с одинаковой подписью: числа попадут в один период."""
    if result.form != WIDE:
        return
    for _territory, values in _blocks(result):
        groups: dict[str, list[int]] = defaultdict(list)
        for column in result.value_columns:
            if column.index in values and column.header:
                groups[column.header].append(column.index)
        result.same_headers.extend(
            {"header": header, "columns": [index + 1 for index in indexes]}
            for header, indexes in groups.items()
            if len(indexes) > 1
        )


def _transposed(loaded: Loaded) -> Recognition | None:
    """Регионы в строке шапки, годы — в первом столбце."""
    for index, row in enumerate(loaded.rows[:30]):
        labels = [cell_text(cell).strip() for cell in row]
        if len(matching.subjects_in(labels)) < MIN_REGIONS:
            continue
        below = [line[0] for line in loaded.rows[index + 1 :] if line]
        if below and sum(_is_period(value) for value in below) / len(below) >= PERIOD_SHARE:
            columns = _bare_columns(loaded)
            columns[0].role = columns[0].guessed = PERIOD
            for column in columns[1:]:
                column.header = labels[column.index] if column.index < len(labels) else ""
                column.role = column.guessed = VALUE
            result = Recognition(
                form=TRANSPOSED, columns=columns, header_rows=[index], data_start=index + 1
            )
            result.labels = {label: 1 for label in labels[1:] if label}
            result.territories = matching.match_column(result.labels)
            return result
    return None


def _bare_columns(loaded: Loaded) -> list[ColumnInfo]:
    """Заполненные столбцы остаются доступны для ручной разметки без угаданной шапки."""
    width = max((len(row) for row in loaded.rows), default=0)
    return [
        ColumnInfo(
            index=index,
            header="",
            distinct=loaded.distinct[index]
            if index in loaded.distinct
            else len(loaded.column_values(index)),
        )
        for index in range(width)
    ]


def as_stamp(column: ColumnInfo) -> Stamp | None:
    """Период столбца значений широкой таблицы."""
    if not column.stamp:
        return None
    return Stamp(
        column.stamp["year"], Period.from_key(column.stamp["period"]), tuple(column.stamp["notes"])
    )
