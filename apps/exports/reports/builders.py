"""
Сборка отчётов из данных склада — одним обращением на таблицу.

Каждый отчёт несёт реквизиты: источник, версию набора и дату формирования.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from django.conf import settings
from django.utils import timezone, translation
from django.utils.translation import gettext

from apps.catalog.constants import ValueFlag
from apps.catalog.indicator import describe_series
from apps.catalog.models import Series, Territory
from apps.catalog.monthly import monthly_spec
from apps.catalog.passport import Position, build_passport
from apps.catalog.provenance import origin_of_year, release_phrase, source_title
from apps.catalog.status import series_status
from apps.catalog.versions import current_version_code
from apps.rankings.comparability import RankContext, rank_context
from apps.sources.collect import SOURCES
from apps.sources.registry import registry
from apps.warehouse.queries import (
    COUNTRY_CODE,
    available_years,
    featured_set,
    rank_history,
    ranked_years,
    ranking_table,
    region_directory,
    region_panel,
    series_metadata,
    series_timeline_multi,
    territory_coverage,
    territory_profile,
)
from apps.warehouse.queries.monthly import month_observations
from apps.warehouse.queries.sources import source_years
from apps.warehouse.routing import is_user_key

from ..constants import ReportKind
from .base import (
    COLUMN_INTEGER,
    COLUMN_NUMBER,
    COLUMN_TEXT,
    Column,
    ReportDocument,
    Section,
    Table,
    project_credit,
)


class ReportParameterError(ValueError):
    """Параметры задания не позволяют собрать отчёт."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.public_message = message


def build_report(kind: str, parameters: dict[str, Any], *, max_rows: int) -> ReportDocument:
    """Собрать отчёт указанного вида по его параметрам."""
    builders = {
        ReportKind.SERIES: build_series_report,
        ReportKind.MONTHLY: build_monthly_report,
        ReportKind.TERRITORY: build_territory_report,
        ReportKind.RANKING: build_ranking_report,
    }
    builder = builders.get(ReportKind(kind))
    if builder is None:  # pragma: no cover - вид ограничен перечислением
        raise ReportParameterError(gettext("Неизвестный вид отчёта: %(kind)s") % {"kind": kind})
    return builder(parameters, max_rows=max_rows)


# ---------------------------------------------------------------------------------------
# Отчёт по ряду наблюдений
# ---------------------------------------------------------------------------------------


def build_monthly_report(parameters: dict[str, Any], *, max_rows: int) -> ReportDocument:
    """Собрать таблицу «субъекты × месяцы» с исходной точностью значений."""
    from .monthly import monthly_section

    key = str(parameters.get("series", ""))
    spec = monthly_spec(key)
    if spec is None:
        raise ReportParameterError(gettext("У ряда нет помесячных данных"))
    observations, _ = month_observations(key, kind=spec.chart_kind, limit=None)
    if not observations:
        raise ReportParameterError(gettext("У ряда нет помесячных данных"))

    periods = sorted({f"{row['year']:04d}-{row['month']:02d}" for row in observations})
    panel: dict[str, dict[str, Any]] = defaultdict(dict)
    for row in observations:
        period = f"{row['year']:04d}-{row['month']:02d}"
        panel[row["territory_code"]][period] = row["value"]
    language = "en" if translation.get_language() == "en" else "ru"
    columns = [Column("territory", gettext("Субъект Российской Федерации"), COLUMN_TEXT, width=42)]
    columns.extend(
        Column(period, period, COLUMN_NUMBER, width=14, decimals=spec.precision)
        for period in periods
    )
    rows = [
        {"territory": region[f"name_{language}"], **panel.get(region["territory_code"], {})}
        for region in region_directory()[:max_rows]
    ]
    return ReportDocument(
        calculation={"series": key, "periods": periods, "source": observations[0]["source_code"]},
        title=spec.title,
        subtitle=gettext("Значения по субъектам и месяцам"),
        meta=[
            (gettext("Единица измерения"), spec.chart_unit),
            (gettext("Период"), f"{periods[0]} — {periods[-1]}"),
            (gettext("Источник"), source_title(observations[0]["source_code"])),
            _generated_at(),
        ],
        sections=[monthly_section(spec, Table(columns=columns, rows=rows))],
        footer=project_credit(),
    )


def _field(row: dict[str, Any], key: str) -> str:
    """Название на языке интерфейса с запасным вариантом для пользовательских данных."""
    if translation.get_language() == "en" and row.get(f"{key}_en"):
        return str(row[f"{key}_en"])
    return str(row.get(f"{key}_ru") or row.get(key) or "")


def _labels(metadata: dict[str, Any]) -> dict[str, str]:
    return {
        key: str(metadata[key])
        for key in ("full_title_ru", "full_title_en", "unit_name_ru", "unit_name_en")
        if metadata.get(key)
    }


def _breaks(
    key: str, years: list[int], regions: list[dict[str, Any]]
) -> tuple[list[int], list[list[int]]]:
    """Даты вертикальных отметок и границы отрезков каждой линии."""
    from apps.catalog.selectors import resolve_series
    from apps.compare.panel import timeline_breaks

    if len(years) <= 1:
        return [], []
    series = resolve_series(key)
    if not series or series.key != key:
        return [], []
    codes = [row["territory_code"] for row in regions]
    marks = [m for m in timeline_breaks(series, codes, years) if m["year"] > years[0]]
    return sorted({m["year"] for m in marks}), [
        sorted({m["year"] for m in marks if not m.get("code") or m["code"] == code})
        for code in codes
    ]


def _break_note(affected: list[int]) -> list[str]:
    if not affected:
        return []
    return [
        gettext(
            "Разрывы сопоставимости (%(years)s). Для затронутых регионов "
            "сравнивайте данные до и после этих дат с осторожностью."
        )
        % {"years": ", ".join(map(str, affected))}
    ]


def _comparison_totals(key: str, codes: list[str], years: list[int]) -> dict[str, dict[str, Any]]:
    """Явно выбранные в динамике итоги берём из источника, без сложения субъектов."""
    totals = [
        code
        for code in codes
        if code == COUNTRY_CODE or code.startswith("FD-") or code.endswith("-AGG")
    ]
    if not totals:
        return {}
    names = Territory.objects.filter(code__in=totals).in_bulk(field_name="code")
    values = series_timeline_multi(key, list(names), first_year=years[0], last_year=years[-1])
    return {
        code: {
            "territory_code": code,
            "name": item.name,
            "values": {point["year"]: point["value"] for point in values.get(code, [])},
        }
        for code, item in names.items()
    }


def build_series_report(parameters: dict[str, Any], *, max_rows: int) -> ReportDocument:
    """Собрать таблицу «регионы × годы» по одному ряду наблюдений; пропуски — пропусками."""
    series_key = str(parameters.get("series", ""))
    metadata = series_metadata(series_key)
    if metadata is None:
        raise ReportParameterError(gettext("Ряд наблюдений не найден"))

    panel = region_panel(series_key)
    years = sorted(panel)
    first_year = _as_int(parameters.get("first_year"))
    last_year = _as_int(parameters.get("last_year"))
    if first_year:
        years = [year for year in years if year >= first_year]
    if last_year:
        years = [year for year in years if year <= last_year]
    if parameters.get("periods"):
        requested = set(str(parameters["periods"]).split(","))
        years = [year for year in years if str(year) in requested]
    if not years:
        raise ReportParameterError(gettext("За выбранный период значений нет"))

    regions = region_directory()[:max_rows]
    totals = {}
    if parameters.get("regions"):
        codes = str(parameters["regions"]).split(",")
        lookup = {row["territory_code"]: row for row in regions}
        totals = _comparison_totals(series_key, codes, years)
        lookup.update(totals)
        regions = [lookup[code] for code in dict.fromkeys(codes) if code in lookup][:max_rows]
        if not regions:
            raise ReportParameterError(gettext("По выбранным регионам нет строк"))

    columns = [
        Column(
            "territory",
            gettext("Территория") if totals else gettext("Субъект Российской Федерации"),
            COLUMN_TEXT,
            width=42,
        )
    ]
    decimals = _decimals(series_key)
    columns += [
        Column(str(year), str(year), COLUMN_NUMBER, width=12, decimals=decimals) for year in years
    ]

    rows: list[dict[str, Any]] = []
    filled = 0
    for region in regions:
        row: dict[str, Any] = {"territory": _field(region, "name")}
        for year in years:
            code = region["territory_code"]
            value = (
                totals[code]["values"].get(year)
                if code in totals
                else panel.get(year, {}).get(code)
            )
            row[str(year)] = value
            filled += value is not None
        rows.append(row)

    total_cells = len(regions) * len(years)
    coverage = filled / total_cells if total_cells else 0.0
    counts = {
        year: sum(1 for value in panel.get(year, {}).values() if value is not None)
        for year in years
    }
    origins = _value_sources(series_key, years, counts)

    period = _span(years)
    marks, boundaries = _breaks(series_key, years, regions)
    document = ReportDocument(
        calculation={
            "series": series_key,
            **_labels(metadata),
            "periods": years,
            "regions": [row["territory_code"] for row in regions],
        },
        title=_field(metadata, "full_title"),
        subtitle=(
            gettext("Значения по территориям, %(period)s")
            if totals
            else gettext("Значения по субъектам Российской Федерации, %(period)s")
        )
        % {"period": period},
        meta=_meta_block(
            [
                (
                    gettext("Единица измерения"),
                    _field(metadata, "unit_name") or gettext("не указана"),
                ),
                (gettext("Годы"), period),
                (
                    gettext("Территорий в таблице") if totals else gettext("Субъектов в таблице"),
                    str(len(regions)),
                ),
                (gettext("Заполненность"), f"{coverage * 100:.1f} %"),
                *_status_row(series_key),
            ],
            **_sources_of(series_key),
        ),
        sections=[
            Section(
                heading=gettext("Значения показателя"),
                paragraphs=[
                    gettext(
                        "Итоги по стране и округам нельзя складывать с данными регионов. "
                        "Прочерк означает отсутствие наблюдения."
                    )
                    if totals
                    else gettext(
                        "Прочерк означает отсутствие наблюдения за год, а не нулевое значение. "
                        "Строки соответствуют субъектам Российской Федерации без составных "
                        "территорий: их включение привело бы к двойному учёту."
                    ),
                    *_break_note(marks),
                    *([origins] if origins else []),
                ],
                tables=[
                    Table(
                        columns=columns,
                        rows=rows,
                        title=_field(metadata, "full_title"),
                        note=_coverage_note(metadata),
                        initial_period=str(_as_int(parameters.get("year")) or ""),
                        breaks=marks,
                        row_breaks=boundaries,
                    )
                ],
            )
        ],
        footer=project_credit(),
    )
    return document


# ---------------------------------------------------------------------------------------
# Паспорт региона
# ---------------------------------------------------------------------------------------


def build_territory_report(parameters: dict[str, Any], *, max_rows: int) -> ReportDocument:
    """
    Собрать паспорт субъекта из тех же выводов, что на странице (``apps.catalog.passport``).

    """
    code = str(parameters.get("territory", ""))
    territory = Territory.objects.filter(code=code).first()
    profile = territory_profile(code)
    if territory is None or profile is None:
        raise ReportParameterError(gettext("Территория не найдена"))

    coverage = territory_coverage(code)
    passport = build_passport(code)
    # Доход в фиксированных наборах на странице — у плиток, в документе — строкой главного.
    summary = [*passport.summary, *([passport.baskets] if passport.baskets else [])]
    rank_rows = [_position_row(position) for position in passport.positions[:max_rows]]
    strength_rows = [_position_row(position) for position in passport.strengths]
    weakness_rows = [_position_row(position) for position in passport.weaknesses]
    stopped = _discontinued_paragraph(passport.discontinued)
    origins = _origin_paragraph(passport.positions[:max_rows])
    external = _external_sources(passport.positions[:max_rows])

    rank_columns = [
        Column("theme", gettext("Тема"), COLUMN_TEXT, width=20),
        Column("title", gettext("Показатель"), COLUMN_TEXT, width=40),
        Column("year", gettext("Год"), COLUMN_INTEGER, width=8),
        Column("value", gettext("Значение"), COLUMN_NUMBER, width=14),
        Column("unit", gettext("Единица"), COLUMN_TEXT, width=18),
        Column("rank", gettext("Место"), COLUMN_INTEGER, width=8),
        Column("of", gettext("Из"), COLUMN_INTEGER, width=8),
        Column("standing", gettext("Положение"), COLUMN_TEXT, width=30),
        Column("versus", gettext("С Россией"), COLUMN_TEXT, width=28),
        Column("trend", gettext("За пять лет"), COLUMN_TEXT, width=40),
    ]

    sections = [
        Section(
            heading=gettext("Главное"),
            paragraphs=[
                gettext("Федеральный округ: %(name)s.")
                % {"name": territory.parent.name if territory.parent else "—"},
                gettext("Административный центр: %(name)s.") % {"name": territory.capital or "—"},
                *summary,
                gettext(
                    "Полнота данных: значения есть по %(filled)s рядам из "
                    "%(total)s, пригодных для анализа."
                )
                % {
                    "filled": coverage.get("series_with_values", 0),
                    "total": coverage.get("series_total", 0),
                },
            ],
        ),
        Section(
            heading=gettext("Сильные стороны"),
            paragraphs=[
                gettext(
                    "Показатели основного набора, по которым субъект входит в число 15 % лучших "
                    "с учётом направленности показателя."
                ),
            ],
            tables=[
                Table(
                    columns=_strength_columns(),
                    rows=strength_rows,
                    title=gettext("Сильные стороны"),
                )
            ],
        ),
        Section(
            heading=gettext("Слабые стороны"),
            paragraphs=[
                gettext(
                    "Показатели основного набора, по которым субъект входит в число 15 % худших."
                ),
            ],
            tables=[
                Table(
                    columns=_strength_columns(), rows=weakness_rows, title=gettext("Слабые стороны")
                )
            ],
        ),
        Section(
            heading=gettext("Основные показатели"),
            paragraphs=[
                gettext(
                    "Для каждого показателя взят последний год, за который рассчитано место. "
                    "Первое место — лучшее с учётом направленности; у показателей без оценки "
                    "и у величин, зависящих от размера региона, — наибольшее значение. "
                    "Изменение за пять лет не приводится, если в этот срок источник менял "
                    "методику или круг наблюдения. Изменение денежных показателей названо "
                    "реальным — за вычетом роста цен, а в скобках — в рублях."
                ),
                *stopped,
                *origins,
            ],
            tables=[
                Table(columns=rank_columns, rows=rank_rows, title=gettext("Основные показатели"))
            ],
        ),
    ]

    return ReportDocument(
        calculation={
            "territory": territory.code,
            "full_title_ru": territory.name_ru,
            "full_title_en": territory.name_en,
        },
        title=gettext("Паспорт региона: %(name)s") % {"name": territory.name},
        subtitle=gettext("Основные показатели и положение среди регионов"),
        meta=_meta_block(
            [
                (gettext("Код субъекта"), territory.code),
                (gettext("Федеральный округ"), territory.parent.name if territory.parent else "—"),
                (gettext("Показателей в отчёте"), str(len(rank_rows))),
            ],
            external=external,
        ),
        sections=sections,
        footer=project_credit(),
    )


def _discontinued_paragraph(positions: list[Position]) -> list[str]:
    """Абзац о показателях, публикацию которых источник прекратил; пусто — таких нет."""
    by_year: dict[int, list[str]] = {}
    for position in positions:
        if position.status is not None and position.status.since is not None:
            by_year.setdefault(position.status.since, []).append(
                position.series.short_title.lower()
            )
    if not by_year:
        return []
    parts = [
        gettext("в %(year)s году — %(names)s") % {"year": year, "names": ", ".join(titles)}
        for year, titles in sorted(by_year.items())
    ]
    return [
        gettext("Росстат прекратил публикацию показателей: ")
        + "; ".join(parts)
        + gettext(". Их значения больше не обновятся.")
    ]


def _position_row(position: Position) -> dict[str, Any]:
    """Строка таблицы паспорта: значение, место и выводы словами."""
    theme = featured_set().theme(position.series.theme)
    return {
        "theme": theme.title if theme else "",
        "title": position.series.short_title,
        "year": position.year,
        "value": position.value,
        "unit": position.series.unit_label,
        "rank": position.place,
        "of": position.territories,
        "standing": position.standing,
        "versus": position.versus_country,
        "trend": position.trend,
    }


# ---------------------------------------------------------------------------------------
# Рейтинг регионов
# ---------------------------------------------------------------------------------------


def build_ranking_report(parameters: dict[str, Any], *, max_rows: int) -> ReportDocument:
    """Собрать рейтинг субъектов по ряду за год с изменением позиции."""
    series_key = str(parameters.get("series", ""))
    metadata = series_metadata(series_key)
    if metadata is None:
        raise ReportParameterError(gettext("Ряд наблюдений не найден"))

    years = ranked_years(series_key) or available_years(series_key)
    if not years:
        raise ReportParameterError(gettext("Рейтинг по этому ряду не рассчитан"))

    supplied = parameters.get("year")
    year = _as_int(supplied) if supplied not in ("", None) else years[-1]
    if year is None or year not in years:
        closest = min(years, key=lambda item: abs(item - year)) if year else years[-1]
        raise ReportParameterError(
            gettext("Нет рейтинга за указанный год. Доступный год — %(year)s.") % {"year": closest}
        )
    base = _as_int(parameters.get("base"))
    if parameters.get("base") not in (None, "") and (base not in years or base == year):
        raise ReportParameterError(gettext("Выберите другой доступный год сравнения."))
    previous_year = (
        base
        if base in years and base != year
        else next((item for item in reversed(years) if item < year), None)
    )
    ascending = _ranking_ascending(series_key, parameters)
    district = str(parameters.get("district") or "")

    rows_raw = ranking_table(
        series_key,
        year,
        previous_year=previous_year,
        ascending=ascending,
    )
    if district:
        rows_raw = [row for row in rows_raw if row.get("district_code") == district]
        if not rows_raw:
            raise ReportParameterError(gettext("По выбранным регионам нет строк"))
    rows_raw = rows_raw[:max_rows]
    forward = previous_year is None or previous_year < year

    columns = [
        Column("rank", gettext("Место"), COLUMN_INTEGER, width=8),
        Column("territory", gettext("Субъект"), COLUMN_TEXT, width=40),
        Column("district", gettext("Федеральный округ"), COLUMN_TEXT, width=28),
        Column(
            "value", gettext("Значение"), COLUMN_NUMBER, width=16, decimals=_decimals(series_key)
        ),
        Column("ratio", gettext("К среднему по стране"), COLUMN_NUMBER, width=16),
        Column("change", gettext("Изменение места"), COLUMN_INTEGER, width=14),
    ]

    rank_key = "rank_asc" if ascending else "rank_desc"
    previous_key = "previous_rank_asc" if ascending else "previous_rank_desc"

    rows = [
        {
            "rank": row[rank_key],
            "territory": _field(row, "name"),
            "district": _field(row, "district_name") or "—",
            "value": row["value"],
            "ratio": row.get("ratio_to_country"),
            "change": (
                (row[previous_key] - row[rank_key]) * (1 if forward else -1)
                if row.get(previous_key) is not None and row.get(rank_key) is not None
                else None
            ),
        }
        for row in rows_raw
    ]
    full_count = len(region_directory())
    slice_note = (
        gettext("За %(year)s год в рейтинге %(count)s из %(total)s субъектов.")
        % {
            "year": year,
            "count": len(rows),
            "total": full_count,
        }
        if not district and full_count
        else ""
    )
    context_rank = rank_context(series_key)
    pair = context_rank.notice([year, previous_year or year])
    tables = [
        Table(
            columns=columns,
            rows=rows,
            title=_field(metadata, "full_title"),
            note=" ".join(filter(None, [slice_note, _coverage_note(metadata), pair.text])),
        )
    ]
    history = _places_table(series_key, rows_raw, years, year, rank_key, context_rank=context_rank)
    if history is not None:
        tables.append(history)

    direction = gettext("по возрастанию значения") if ascending else gettext("по убыванию значения")
    document = ReportDocument(
        calculation={
            "series": series_key,
            **_labels(metadata),
            "year": year,
            "base": previous_year,
            "order": "asc" if ascending else "desc",
            "district": district,
        },
        title=gettext("Рейтинг субъектов: %(title)s") % {"title": _field(metadata, "full_title")},
        subtitle=gettext("%(year)s год, %(direction)s") % {"year": year, "direction": direction},
        meta=_meta_block(
            [
                (
                    gettext("Единица измерения"),
                    _field(metadata, "unit_name") or gettext("не указана"),
                ),
                (gettext("Год"), str(year)),
                (gettext("Год сравнения"), str(previous_year) if previous_year else "—"),
                *([(gettext("Федеральный округ"), _district_name(district))] if district else []),
                (gettext("Субъектов в рейтинге"), str(len(rows))),
                *_origin_row(series_key, year),
                *_status_row(series_key),
            ],
            **_sources_of(series_key),
        ),
        sections=[
            Section(
                heading=gettext("Рейтинг"),
                paragraphs=[
                    *(
                        [
                            gettext(
                                "Изменение места за %(first)s → %(last)s. "
                                "Плюс означает подъём в рейтинге."
                            )
                            % {"first": min(year, previous_year), "last": max(year, previous_year)}
                        ]
                        if previous_year
                        else []
                    ),
                    gettext("Места рассчитаны до округления значений."),
                ],
                tables=tables,
            )
        ],
        footer=project_credit(),
    )
    if parameters.get("view") in ("map", "distribution"):
        from .map_report import add_map

        add_map(document, parameters)
    return document


# История мест в выгрузке — те же годы, что на графике и в столбце таблицы.
RANKING_HISTORY_YEARS = 10
# Точность значения, когда ряда нет в каталоге.
DEFAULT_DECIMALS = 2


def _decimals(series_key: str) -> int:
    """Точность показателя, как на страницах сайта: документ не печатает лишних знаков."""
    series = Series.objects.select_related("indicator").filter(key=series_key).first()
    return describe_series(series).precision if series else DEFAULT_DECIMALS


def _ranking_ascending(series_key: str, parameters: dict[str, Any]) -> bool:
    """Порядок мест: явный выбор страницы, иначе — по смыслу показателя, как на странице."""
    from apps.catalog.models import Series
    from apps.rankings.panel import first_at_smallest

    order = parameters.get("order")
    if order in ("asc", "desc"):
        return order == "asc"
    if parameters.get("ascending"):
        return True
    series = None if is_user_key(series_key) else Series.objects.filter(key=series_key).first()
    return series is not None and first_at_smallest(series, None)


def _district_name(code: str) -> str:
    """Название федерального округа по коду; неизвестный — кодом."""
    territory = Territory.objects.filter(code=code).first()
    return territory.name if territory else code


def _places_table(
    series_key: str,
    rows: list[dict[str, Any]],
    years: list[int],
    year: int,
    rank_key: str,
    *,
    context_rank: RankContext,
) -> Table | None:
    """Места по годам за последние годы до года рейтинга: регионы × годы, числами."""
    window = [item for item in years if year - RANKING_HISTORY_YEARS < item <= year]
    if len(window) < 2 or not rows:  # noqa: PLR2004 — истории по одному году нет
        return None
    codes = [row["territory_code"] for row in rows]
    history = rank_history(series_key, codes, first_year=window[0], last_year=window[-1])
    columns = [Column("territory", gettext("Субъект"), COLUMN_TEXT, width=40)] + [
        Column(f"y{item}", str(item), COLUMN_INTEGER, width=8) for item in window
    ]
    table_rows = []
    for row in rows:
        places = {
            point["year"]: point[rank_key] for point in history.get(row["territory_code"], [])
        }
        table_rows.append(
            {"territory": _field(row, "name"), **{f"y{item}": places.get(item) for item in window}}
        )
    return Table(
        columns=columns,
        rows=table_rows,
        title=gettext("Места по годам"),
        note=context_rank.notice(window).text,
    )


# ---------------------------------------------------------------------------------------
# Общие части
# ---------------------------------------------------------------------------------------


def _strength_columns() -> list[Column]:
    """Столбцы таблицы сильных и слабых сторон."""
    return [
        Column("title", gettext("Показатель"), COLUMN_TEXT, width=40),
        Column("year", gettext("Год"), COLUMN_INTEGER, width=8),
        Column("value", gettext("Значение"), COLUMN_NUMBER, width=14),
        Column("unit", gettext("Единица"), COLUMN_TEXT, width=18),
        Column("rank", gettext("Место"), COLUMN_INTEGER, width=8),
        Column("of", gettext("Из"), COLUMN_INTEGER, width=8),
        Column("versus", gettext("С Россией"), COLUMN_TEXT, width=28),
    ]


def _status_row(series_key: str) -> list[tuple[str, str]]:
    """Реквизит «Публикация» по справочнику состояния рядов; нет сведений — нет строки."""
    status = series_status(series_key)
    if status is None:
        return []
    return [(gettext("Публикация"), f"{status.label.capitalize()}. {status.detail}")]


def _origin_row(series_key: str, year: int) -> list[tuple[str, str]]:
    """Реквизит «Значения года», если они не из набора: издание, признаки, способ расчёта."""
    origin = origin_of_year(series_key, year)
    if origin is None:
        return []
    return [(gettext("Значения года"), origin.text)]


def _coverage_note(metadata: dict[str, Any]) -> str:
    """Примечание о покрытии ряда."""
    coverage = metadata.get("region_coverage")
    completeness = metadata.get("completeness")
    if coverage is None or completeness is None:
        return ""
    return gettext(
        "За всю историю ряда охвачено %(regions)s %% субъектов. "
        "Заполненность наблюдений — %(coverage)s %%."
    ) % {"regions": f"{coverage * 100:.0f}", "coverage": f"{completeness * 100:.0f}"}


def _generated_at() -> tuple[str, str]:
    return gettext("Отчёт сформирован"), timezone.localtime().strftime("%d.%m.%Y %H:%M %Z")


def _meta_block(
    extra: list[tuple[str, str]],
    *,
    dataset: bool = True,
    external: list[str] | tuple[str, ...] = (),
    own: str = "",
) -> list[tuple[str, str]]:
    """
    Собрать блок реквизитов: источники значений с условиями использования и дату отчёта.

    ``dataset`` — в отчёте есть значения набора (его обработка и лицензия CC BY указываются
    всегда, когда он источник); ``external`` — коды внешних источников; ``own`` — реквизит
    таблицы, загруженной пользователем.
    """
    rows = list(extra)
    if own:
        rows.append((gettext("Источник данных"), own))
    if dataset:
        rows += [
            (
                gettext("Источник данных"),
                f"Rosstat, {settings.DATA_SOURCE_TITLE_EN}"
                if translation.get_language() == "en"
                else f"{settings.DATA_SOURCE_ORIGIN}, {settings.DATA_SOURCE_TITLE}",
            ),
            (
                gettext("Обработка"),
                "Tochno" if translation.get_language() == "en" else settings.DATA_SOURCE_PROCESSOR,
            ),
            (gettext("Версия набора"), current_version_code()),
            (gettext("Лицензия"), settings.DATA_SOURCE_LICENSE),
        ]
    for index, code in enumerate(external):
        module = SOURCES.get(code)
        if module is None:
            continue
        label = gettext("Источник данных") if not dataset and index == 0 else gettext("Также")
        rows.append(
            (
                label,
                f"{module.publisher_en}, “{module.title_en}” · {module.licence_en}"
                if translation.get_language() == "en"
                else f"{module.publisher_ru}, «{module.title_ru}»; {module.licence_ru}",
            )
        )
    rows.append(_generated_at())
    return rows


def _sources_of(series_key: str) -> dict[str, Any]:
    """Источники значений ряда для реквизитов: набор, внешние источники или таблица пользователя."""
    if is_user_key(series_key):
        from apps.userdata.series import user_series

        found = user_series(series_key)
        with translation.override("ru"):
            line = found.source_line() if found is not None else ""
        return {"dataset": False, "external": [], "own": line}
    external = sorted({row["source_code"] for row in source_years(series_key)})
    return {"dataset": series_key not in registry().by_key, "external": external}


def _external_sources(positions: list[Position]) -> list[str]:
    """Внешние источники значений в таблице паспорта."""
    found: set[str] = set()
    for position in positions:
        origin = position.origin
        if origin is not None:
            found.add(origin.source_code)
    return sorted(found)


def _value_sources(series_key: str, years: list[int], counts: dict[int, int]) -> str:
    """
    Сноска об источниках значений по годам: набор, выпуски Росстата, Банка России, ФНС.

    Год, в котором выпуск дал значения не всех субъектов, отмечается их числом.
    """
    rows = [row for row in source_years(series_key) if row["year"] in years]
    if not rows:
        return ""
    # Выпуск → пометка года → годы: годы с одной пометкой сворачиваются в отрезки.
    releases: dict[tuple[str, str, Any], dict[str, list[int]]] = defaultdict(
        lambda: defaultdict(list)
    )
    external: dict[int, int] = defaultdict(int)
    for row in rows:
        year = int(row["year"])
        values = int(row["values"])
        external[year] += values
        notes = []
        if values < counts.get(year, 0):
            notes.append(gettext("субъектов: %(count)s") % {"count": values})
        if ValueFlag.PRELIMINARY in ValueFlag(int(row["flags"] or 0)):
            notes.append(gettext("предварительные"))
        key = (row["source_code"], row["edition_label"], row.get("released_on"))
        releases[key][", ".join(notes)].append(year)
    parts = []
    dataset_years = [year for year in years if counts.get(year, 0) > external.get(year, 0)]
    if dataset_years:
        parts.append(
            gettext("набор «Если быть точным» — %(years)s") % {"years": _span(dataset_years)}
        )
    for (code, label, released), groups in releases.items():
        items = [_span(group) + (f" ({note})" if note else "") for note, group in groups.items()]
        parts.append(
            f"{source_title(code)}, {release_phrase(label, released)} — {'; '.join(items)}"
        )
    return gettext("Источники значений: ") + "; ".join(parts) + "."


def _span(years: list[int]) -> str:
    """Годы отрезками: «2001–2023, 2025»."""
    runs: list[list[int]] = []
    for year in sorted(set(years)):
        if runs and year == runs[-1][-1] + 1:
            runs[-1].append(year)
        else:
            runs.append([year])
    return ", ".join(f"{run[0]}–{run[-1]}" if len(run) > 1 else str(run[0]) for run in runs)


def _lower_first(text: str) -> str:
    """Строчная первая буква, кроме сокращений: «ВРП на душу» остаётся как есть."""
    if len(text) > 1 and text[1].islower():
        return text[0].lower() + text[1:]
    return text


def _origin_paragraph(positions: list[Position]) -> list[str]:
    """Абзац о значениях не из набора: по источникам, с годами и пометками."""
    groups: dict[str, list[str]] = defaultdict(list)
    for position in positions:
        origin = position.origin
        if origin is None:
            continue
        notes = [str(position.year)]
        if origin.is_preliminary:
            notes.append(gettext("предварительные"))
        elif origin.is_computed:
            notes.append(gettext("расчёт RegionLens"))
        groups[origin.source_text].append(
            f"{_lower_first(position.series.short_title)} ({', '.join(notes)})"
        )
    if not groups:
        return []
    listed = "; ".join(f"{source}: {', '.join(items)}" for source, items in groups.items())
    return [gettext("Значения не из набора «Если быть точным». %(list)s.") % {"list": listed}]


def _as_int(value: Any) -> int | None:
    """Привести значение параметра к целому, не падая на мусоре."""
    try:
        return int(value)
    except TypeError, ValueError:
        return None
