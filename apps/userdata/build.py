"""
Сборка набора: извлечённые наблюдения и описание показателей → файл DuckDB со схемой склада.

Схема — та же, что у склада (``apps/warehouse/sql/schema.sql``), поэтому выборки холста
и витрины (``marts.build_*``) работают на файле набора без изменений. В файл попадают
территории справочника, ряды таблицы, область без автономных округов (для сумм — итог
за вычетом округов, с пометкой «рассчитано»), пересчёты сумм на жителей и на км²
и строки вне справочника — отдельной таблицей: на карту и в рейтинг они не попадают.
Всё считается в DuckDB одним проходом по всем рядам. Файл неизменяем: новая сборка
пишет новый файл.

Значения рядов таблицы каждой версии — выпуски ``fact_vintage`` и ``dim_edition``, как
сборники в складе: новая версия переносит выпуски прежних из их файла и добавляет свой,
витрина пересмотров (``mart_revision``) и отчёт о различиях с прежней версией строятся
на них.
"""

from __future__ import annotations

import logging
import re
import time
from itertools import pairwise
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pyarrow as pa
from django.conf import settings
from django.db import transaction
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from apps.core.templatetags.formatting import LARGE_VALUE_THRESHOLD, SMALL_VALUE_THRESHOLD
from apps.warehouse import routing
from apps.warehouse.duckdb_client import (
    DataSource,
    close_dataset,
    dataset_connection,
    open_build_file,
)
from apps.warehouse.etl import marts
from apps.warehouse.etl.dimensions import load_territories
from apps.warehouse.etl.facts import build_revisions
from apps.warehouse.queries import COUNTRY_CODE

from . import (
    extract,
    formula_store,
    formulas,
    indicators,
    jobs,
    matching,
    monthly,
    naming,
    operations,
    recognize,
    semantics,
)
from .models import Dataset, DatasetSeries, DatasetVersion

logger = logging.getLogger(__name__)

SCHEMA = Path(settings.BASE_DIR) / "apps" / "warehouse" / "sql" / "schema.sql"
SECTION_CODE = "userdata"
# Множитель и подпись пересчёта суммы.
PER_FACTORS = {
    # На одного жителя множитель выбирается при сборке — по разряду значений.
    DatasetSeries.Derived.PER_1.value: 1,
    DatasetSeries.Derived.PER_1000.value: 1_000,
    DatasetSeries.Derived.PER_10000.value: 10_000,
    DatasetSeries.Derived.PER_100000.value: 100_000,
}
PER_SUFFIXES = {
    DatasetSeries.Derived.PER_1.value: "-p1",
    DatasetSeries.Derived.PER_1000.value: "-p1k",
    DatasetSeries.Derived.PER_10000.value: "-p10k",
    DatasetSeries.Derived.PER_100000.value: "-p100k",
    DatasetSeries.Derived.PER_KM2.value: "-km2",
}
# Пересчёты (этап Б): суффикс кода, приписка к названию и единица; пустая единица — как
# у исходного ряда. Названия хранятся как в таблице — по-русски.
RECALC_SUFFIXES = {
    indicators.RECALC_REAL: "-real",
    indicators.RECALC_RUSSIA: "-ru100",
    indicators.RECALC_GROWTH: "-yoy",
    indicators.RECALC_SHARE: "-share",
}
RECALC_TITLES = {
    indicators.RECALC_REAL: "{title} в ценах последнего года",
    indicators.RECALC_RUSSIA: "{title}, Россия = 100",
    indicators.RECALC_GROWTH: "{title}, % к предыдущему году",
    indicators.RECALC_SHARE: "{title}: доля в сумме по субъектам",
}
RECALC_UNITS = {
    indicators.RECALC_RUSSIA: "Россия = 100",
    indicators.RECALC_GROWTH: "% к предыдущему году",
    indicators.RECALC_SHARE: "%",
}
# Свёртка месяцев в год: способ сложения, приписка к названию.
MONTHS_TITLES = {
    indicators.MONTHS_SUM: "{title} за год (сумма месяцев)",
    indicators.MONTHS_MEAN: "{title} за год (среднее за месяц)",
    indicators.MONTHS_DECEMBER: "{title} на конец года (декабрь)",
    indicators.MONTHS_YTD: "{title} за год (январь–декабрь)",
}
SLICE_SUM_VALUE = "сумма по разрезу «{header}»"
# Ответ «прочерк значит нет данных» в рецепте (``dashes``); по умолчанию — явление отсутствует.
DASHES_ABSENT = "absent"
DASHES_MISSING = "missing"
# Ряд индекса потребительских цен (% к предыдущему году) — у рядов склада в ценах года.
CPI_METHOD = "prices"
# Больше производных рядов не собирается: пересчёты умножают ряды таблицы.
MAX_DERIVED = 1500
# Сумма по разрезу — у двух значений и больше.
MIN_FOLD_MEMBERS = 2
REAL_YEARS_SQL = "SELECT derived_key, base_year FROM real_target ORDER BY 1"
# Признаки значения в запросах сборки — как ValueFlag и fact_observation.flags склада:
# 2 — рассчитано (область без округов, пересчёт), 4 — знаменатель заморожен, 8 — ноль
# из прочерка «явление отсутствует», 16 — «0,0», меньше единицы измерения.
# Качество 4 (ValueQuality.ABSENT) — прочерк у доли, средней или индекса: значения нет.

# Наблюдения таблицы: значения рядов таблицы с масштабом показателя; у ряда, в который влиты
# ряды другого показателя, на регион и год — первое непустое значение по порядку источников.
# Прочерк «явление отсутствует» у суммы — ноль с признаком 8, у доли и индекса — без
# значения; если человек ответил, что прочерк значит «нет данных», — пропуск у всех.
# У показателей, чьи нули человек счёл пропусками (zero_sources), нули, записанные числом, —
# пропуски. Исключённые человеком регионы и годы в расчёты не идут — они в user_excluded.
# Область без округов у сумм — итог за вычетом всех округов того же года, если самой
# области в ряду нет.
FACTS_SQL = """
    CREATE TEMP TABLE sourced AS
    WITH read AS (
        SELECT s.series_key, r.territory_code, CAST(r.year AS INTEGER) AS year, s.priority,
               r.value * s.factor AS value, CAST(r.quality AS INTEGER) AS quality,
               CAST(r.flags AS INTEGER) AS flags,
               r.quality = 4 AND p.kind IN ('flow', 'stock', 'sum')
                   AND (SELECT absent_zero FROM choices) AS absent_zero,
               r.quality = 4 AND NOT (SELECT absent_zero FROM choices) AS absent_missing,
               r.value = 0 AND r.quality = 0 AND r.flags = 0
                   AND r.series IN (SELECT source FROM zero_sources) AS placeholder
        FROM raw AS r
        JOIN sources AS s ON s.source = r.series
        JOIN plan AS p ON p.series_key = s.series_key
        WHERE r.territory_code IS NOT NULL
    ),
    marked AS (
        SELECT series_key, territory_code, year, priority,
               CASE WHEN absent_zero THEN 0.0 WHEN placeholder THEN NULL ELSE value END AS value,
               CASE WHEN absent_zero THEN 0 WHEN absent_missing OR placeholder THEN 1
                    ELSE quality END AS quality,
               flags | CASE WHEN absent_zero THEN 8 ELSE 0 END AS flags
        FROM read
    )
    SELECT m.series_key, m.territory_code, m.year, m.value, m.quality, m.flags, m.priority,
           EXISTS (SELECT 1 FROM excluded_territories AS e
                   WHERE e.territory_code = m.territory_code)
           OR EXISTS (SELECT 1 FROM excluded_years AS e WHERE e.year = m.year) AS excluded
    FROM marked AS m
    QUALIFY row_number() OVER (
        PARTITION BY m.series_key, m.territory_code, m.year
        ORDER BY m.value IS NULL, m.priority
    ) = 1;

    CREATE TEMP TABLE facts AS
    SELECT series_key, territory_code, year, value, quality, flags
    FROM sourced
    WHERE NOT excluded;

    CREATE TABLE user_excluded AS
    SELECT series_key, territory_code, CAST(year AS SMALLINT) AS year, value,
           CAST(quality AS TINYINT) AS quality
    FROM sourced
    WHERE excluded
    ORDER BY 1, 2, 3;

    CREATE TEMP TABLE alone AS
    WITH totals AS (
        SELECT f.series_key, n.total, n.alone, n.members, f.year, f.value
        FROM facts AS f
        JOIN plan AS p USING (series_key)
        JOIN (SELECT DISTINCT total, alone, members FROM nested) AS n
          ON f.territory_code = n.total
        WHERE p.kind IN ('flow', 'stock', 'sum') AND p.derived = '' AND f.value IS NOT NULL
    ),
    parts AS (
        SELECT f.series_key, n.total, f.year, sum(f.value) AS value,
               count(f.value) AS filled, min(f.value) AS lowest
        FROM facts AS f
        JOIN nested AS n ON f.territory_code = n.member
        GROUP BY 1, 2, 3
    )
    SELECT t.series_key, t.alone, t.year, t.value - p.value AS value,
           -- Итог меньше суммы округов при неотрицательных значениях: в таблице область
           -- уже без округов, вычитать нечего.
           t.value >= 0 AND p.lowest >= 0 AND t.value < p.value AS impossible
    FROM totals AS t
    JOIN parts  AS p USING (series_key, total, year)
    WHERE p.filled = t.members
      AND NOT EXISTS (
          SELECT 1 FROM facts AS x
          WHERE x.series_key = t.series_key AND x.territory_code = t.alone
      )
    ORDER BY 1, 2, 3;

    INSERT INTO facts
    SELECT series_key, alone, year, value, 0, 2 FROM alone WHERE NOT impossible
"""

# Области, у которых указанный итог с округами меньше суммы округов.
ALONE_CONFLICT_SQL = "SELECT DISTINCT alone FROM alone WHERE impossible ORDER BY 1"

# У доли или среднего область без округов не вычислить: она остаётся пустой.
ALONE_MISSING_SQL = """
    SELECT DISTINCT n.alone
    FROM facts AS f
    JOIN plan AS p USING (series_key)
    JOIN (SELECT DISTINCT total, alone FROM nested) AS n ON f.territory_code = n.total
    WHERE p.kind NOT IN ('flow', 'stock', 'sum') AND p.derived = ''
      AND NOT EXISTS (
          SELECT 1 FROM facts AS x
          WHERE x.series_key = f.series_key AND x.territory_code = n.alone
      )
    ORDER BY 1
"""

# Пересчёт суммы на жителей: численность года значения — среднегодовая, у запаса на начало
# года — на 1 января (``per_basis``); после последнего известного года — последняя
# (знаменатель заморожен, как у рядов склада), до первого — значения нет.
POPULATION_INPUTS_SQL = """
    CREATE TEMP VIEW population_inputs AS
    WITH last AS (
        SELECT basis, territory_code, max(year) AS last_year FROM population GROUP BY 1, 2
    )
    SELECT d.series_key, d.derived, d.factor, f.territory_code, f.year, f.value, f.flags,
           p.year AS base_year, p.population, p.actual_basis
    FROM plan AS d
    JOIN facts AS f ON f.series_key = d.base_key
    LEFT JOIN last AS l ON l.territory_code = f.territory_code AND l.basis = d.per_basis
    LEFT JOIN population AS p ON p.territory_code = f.territory_code AND p.basis = d.per_basis
      AND p.year = least(f.year, l.last_year)
    WHERE d.factor > 0 AND f.value IS NOT NULL
"""

PER_CAPITA_SQL = """
    INSERT INTO facts
    SELECT series_key, territory_code, year, value / population * factor, 0,
           flags | 2 | CASE WHEN base_year < year THEN 4 ELSE 0 END
    FROM population_inputs WHERE population > 0
"""


# Середина значений на одного жителя в единицах таблицы — для выбора разряда единицы.
PER_PERSON_MIDDLE_SQL = """
    WITH last AS (
        SELECT territory_code, max(year) AS last_year FROM population
        WHERE basis = 'mean' GROUP BY 1
    )
    SELECT d.series_key, median(abs(f.value) / p.population)
    FROM plan AS d
    JOIN facts AS f ON f.series_key = d.base_key
    JOIN last  AS l USING (territory_code)
    JOIN population AS p
      ON p.territory_code = f.territory_code AND p.year = least(f.year, l.last_year)
     AND p.basis = 'mean'
    WHERE d.derived = 'per1' AND f.value IS NOT NULL AND f.value <> 0 AND p.population > 0
    GROUP BY 1
"""

PER_AREA_SQL = """
    INSERT INTO facts
    SELECT d.series_key, f.territory_code, f.year, f.value / a.area, 0, f.flags | 2
    FROM plan AS d
    JOIN facts AS f ON f.series_key = d.base_key
    JOIN areas AS a USING (territory_code)
    WHERE d.derived = 'perkm2' AND f.value IS NOT NULL AND a.area > 0
"""

# Свёртки: сумма по разрезу и месяцы в год — по всем рядам-слагаемым, только когда есть
# значения всех; одно слагаемое (декабрь, январь–декабрь) — значение как есть.
FOLD_SQL = """
    INSERT INTO facts
    SELECT m.series_key, f.territory_code, f.year,
           CASE WHEN any_value(m.method) = 'mean' THEN avg(f.value) ELSE sum(f.value) END,
           0,
           CASE WHEN any_value(m.members) > 1 THEN 2 ELSE 0 END
    FROM folds AS m
    JOIN facts AS f ON f.series_key = m.member_key
    WHERE f.value IS NOT NULL
    GROUP BY m.series_key, f.territory_code, f.year
    HAVING count(*) = any_value(m.members)
"""

# В ценах последнего года: значение года t, умноженное на индексы цен региона за годы
# t+1 … T (T — последний год ряда, не позже последнего года индексов). Цепочка индексов
# без пропусков: разность номеров лет в цепочке равна разности самих лет.
REAL_TARGET_SQL = """
    CREATE TEMP TABLE real_target AS
    SELECT d.series_key AS derived_key, d.base_key,
           least(max(f.year), price_year.last_year) AS base_year
    FROM plan AS d
    JOIN facts AS f ON f.series_key = d.base_key
    CROSS JOIN (SELECT max(year) AS last_year FROM cpi WHERE cpi > 0) AS price_year
    WHERE d.derived = 'real' AND f.value IS NOT NULL AND price_year.last_year IS NOT NULL
    GROUP BY 1, 2, price_year.last_year
    ORDER BY 1
"""

REAL_SQL = """
    INSERT INTO facts
    WITH chain AS (
        SELECT territory_code, year, ln(cpi / 100) AS log_factor,
               sum(ln(cpi / 100)) OVER w AS log_chain,
               count(*) OVER w AS position
        FROM cpi
        WHERE cpi > 0
        WINDOW w AS (PARTITION BY territory_code ORDER BY year)
    )
    SELECT t.derived_key, f.territory_code, f.year,
           f.value * exp(b.log_chain - c.log_chain + c.log_factor), 0, f.flags | 2
    FROM real_target AS t
    JOIN facts AS f ON f.series_key = t.base_key
    JOIN chain AS c ON c.territory_code = f.territory_code AND c.year = f.year + 1
    JOIN chain AS b ON b.territory_code = f.territory_code AND b.year = t.base_year
    WHERE f.value IS NOT NULL AND f.year < t.base_year
      AND b.position - c.position + 1 = t.base_year - f.year
    UNION ALL
    SELECT t.derived_key, f.territory_code, f.year, f.value, 0, f.flags | 2
    FROM real_target AS t JOIN facts AS f ON f.series_key = t.base_key AND f.year = t.base_year
    WHERE f.value IS NOT NULL
"""

# Сумма и число субъектов за год — для «России = 100» у сумм
# без строки страны и для доли в сумме.
SUBJECTS_SQL = """
    CREATE TEMP TABLE subjects AS
    SELECT f.series_key, f.year, sum(f.value) AS value, count(f.value) AS filled
    FROM facts AS f
    JOIN dim_territory AS t USING (territory_code)
    WHERE t.level = 'region' AND NOT t.is_aggregate AND f.value IS NOT NULL
    GROUP BY 1, 2
    ORDER BY 1, 2
"""

# Россия = 100: значение страны из таблицы; у суммы без строки страны — сумма субъектов
# за год, в котором есть все субъекты ряда.
RUSSIA_SQL = """
    INSERT INTO facts
    WITH coverage AS (
        SELECT f.series_key, count(DISTINCT f.territory_code) AS size
        FROM facts AS f JOIN dim_territory AS t USING (territory_code)
        WHERE t.level = 'region' AND NOT t.is_aggregate AND f.value IS NOT NULL
        GROUP BY 1
    ), totals AS (
        SELECT series_key, year, value AS total FROM facts
        WHERE territory_code = $country AND value IS NOT NULL
        UNION ALL
        SELECT s.series_key, s.year, s.value FROM subjects AS s
        JOIN coverage AS u ON u.series_key = s.series_key AND s.filled = u.size
        WHERE NOT EXISTS (
            SELECT 1 FROM facts AS c WHERE c.series_key = s.series_key AND c.year = s.year
            AND c.territory_code = $country AND c.value IS NOT NULL
        ) AND EXISTS (
            SELECT 1 FROM plan AS d WHERE d.base_key = s.series_key AND d.derived = 'russia'
            AND d.base_kind IN ('flow', 'stock', 'sum')
        )
    )
    SELECT d.series_key, f.territory_code, f.year, f.value / t.total * 100, 0, f.flags | 2
    FROM plan AS d JOIN facts AS f ON f.series_key = d.base_key
    JOIN totals AS t ON t.series_key = f.series_key AND t.year = f.year
    WHERE d.derived = 'russia' AND f.value IS NOT NULL AND t.total <> 0
"""

# Темп к прошлому году (к тому же периоду прошлого года у рядов «январь–июль»): только
# у положительных значений.
GROWTH_SQL = """
    INSERT INTO facts
    SELECT d.series_key, f.territory_code, f.year, f.value / p.value * 100, 0, f.flags | 2
    FROM plan AS d
    JOIN facts AS f ON f.series_key = d.base_key
    JOIN facts AS p
      ON p.series_key = d.base_key AND p.territory_code = f.territory_code
     AND p.year = f.year - 1
    WHERE d.derived = 'growth' AND f.value >= 0 AND p.value > 0
      AND f.flags & 16 = 0 AND p.flags & 16 = 0
      AND NOT list_contains(d.break_years::INTEGER[], f.year)
"""

# Доля в сумме по субъектам за тот же год.
SHARE_SQL = """
    INSERT INTO facts
    SELECT d.series_key, f.territory_code, f.year, f.value / s.value * 100, 0, f.flags | 2
    FROM plan AS d
    JOIN facts AS f ON f.series_key = d.base_key
    JOIN subjects AS s ON s.series_key = d.base_key AND s.year = f.year
    WHERE d.derived = 'share' AND f.value IS NOT NULL AND s.value <> 0
"""

# Значения рядов с периодом внутри года — в слой месяцев под ключом группы показателя.
MONTHS_SQL = """
    INSERT INTO fact_month
    SELECT p.month_key, f.territory_code, CAST(f.year AS SMALLINT), CAST(p.month AS TINYINT),
           p.month_kind, f.value, CAST(f.quality AS TINYINT), CAST(f.flags AS TINYINT), 'user'
    FROM facts AS f
    JOIN plan AS p USING (series_key)
    JOIN dim_territory AS t USING (territory_code)
    WHERE p.month_key <> ''
    ORDER BY 1, 2, 3, 4
"""

OBSERVATIONS_SQL = """
    INSERT INTO fact_observation
    SELECT f.series_key, s.indicator_code, s.section_code, f.territory_code,
           t.level, t.district_code, t.is_aggregate, CAST(f.year AS SMALLINT),
           f.value, CAST(f.quality AS TINYINT), NULL, NULL, 0, CAST(f.flags AS TINYINT)
    FROM facts AS f
    JOIN dim_series    AS s USING (series_key)
    JOIN dim_territory AS t USING (territory_code)
    ORDER BY f.series_key, f.territory_code, f.year
"""

OUTSIDE_SQL = """
    CREATE TABLE user_outside AS
    SELECT s.series_key, r.label, CAST(r.year AS SMALLINT) AS year, r.value * s.factor AS value,
           CAST(r.quality AS TINYINT) AS quality
    FROM raw AS r
    JOIN sources AS s ON s.source = r.series
    WHERE r.territory_code IS NULL
    ORDER BY 1, 2, 3
"""

# Итоги по рядам: значения, субъекты, годы, целые ли значения и середина — для точности.
SUMMARY_SQL = """
    SELECT f.series_key,
           count(f.value) AS valued,
           count(DISTINCT f.territory_code) FILTER (
               WHERE f.value IS NOT NULL AND t.level = 'region' AND NOT t.is_aggregate
           ) AS regions,
           min(f.year) FILTER (WHERE f.value IS NOT NULL) AS first_year,
           max(f.year) FILTER (WHERE f.value IS NOT NULL) AS last_year,
           bool_and(f.value = round(f.value)) AS integral,
           abs(median(f.value)) AS middle
    FROM fact_observation AS f
    JOIN dim_territory AS t USING (territory_code)
    GROUP BY 1
    ORDER BY 1
"""

# Выпуск версии: значения рядов из таблицы (без пересчётов и формул — они следуют за ними).
VINTAGE_SQL = """
    INSERT INTO fact_vintage
    SELECT f.series_key, f.territory_code, CAST(f.year AS SMALLINT), $edition,
           CAST($edition_year AS SMALLINT), f.value, CAST(f.quality AS TINYINT),
           CAST(f.flags AS TINYINT)
    FROM facts AS f
    JOIN plan AS p USING (series_key)
    WHERE p.derived = ''
    ORDER BY 1, 2, 3
"""
# Выпуски прежних версий из файла прежней сборки (своей при пересборке).
HISTORY_VINTAGE_SQL = """
    SELECT v.* FROM fact_vintage AS v
    JOIN dim_edition AS e USING (edition_code)
    WHERE e.source_code = 'version' AND e.edition_rank < ?
    ORDER BY v.series_key, v.territory_code, v.year, v.edition_code
"""
HISTORY_EDITIONS_SQL = """
    SELECT * FROM dim_edition
    WHERE source_code = 'version' AND edition_rank < ?
    ORDER BY edition_rank
"""
# Различия с прежней версией: изменённые, появившиеся и пропавшие значения.
CHANGES_SQL = """
    WITH before AS (
        SELECT series_key, territory_code, year, value
        FROM fact_vintage WHERE edition_code = $base
    ),
    after AS (
        SELECT series_key, territory_code, year, value
        FROM fact_vintage WHERE edition_code = $edition
    ),
    pairs AS (
        SELECT b.value AS old, a.value AS new
        FROM before AS b
        FULL JOIN after AS a USING (series_key, territory_code, year)
    )
    SELECT
        count(*) FILTER (WHERE old IS NOT NULL AND new IS NOT NULL AND old <> new),
        count(*) FILTER (WHERE old IS NULL AND new IS NOT NULL),
        count(*) FILTER (WHERE old IS NOT NULL AND new IS NULL),
        median(abs((new - old) / old)) FILTER (
            WHERE old IS NOT NULL AND new IS NOT NULL AND old <> new AND old <> 0
        ),
        count(*) FILTER (
            WHERE old IS NOT NULL AND new IS NOT NULL AND old <> 0
              AND abs((new - old) / old) >= 0.05
        )
    FROM pairs
"""
# Территории и годы со значениями в выпуске; столбец — из двух имён схемы.
PRESENT_SQL = {
    column: f"""
        SELECT DISTINCT {column} FROM fact_vintage
        WHERE edition_code = ? AND value IS NOT NULL
        ORDER BY 1
    """  # noqa: S608 — имя столбца — константа модуля, значения — параметрами
    for column in ("territory_code", "year")
}

TOTAL_SQL = """
    SELECT count(f.value),
           count(DISTINCT f.territory_code) FILTER (
               WHERE f.value IS NOT NULL AND t.level = 'region' AND NOT t.is_aggregate
           ),
           min(f.year) FILTER (WHERE f.value IS NOT NULL),
           max(f.year) FILTER (WHERE f.value IS NOT NULL)
    FROM fact_observation AS f
    JOIN dim_territory AS t USING (territory_code)
    JOIN plan AS p USING (series_key)
    WHERE p.derived = ''
"""


def build(version: DatasetVersion) -> None:
    """Собрать файл набора и ряды версии; прежний файл сборки удаляется."""
    started = time.perf_counter()
    if not extract.is_current(version):
        jobs.mark(version, extract=extract.extract(version))
        version.refresh_from_db(fields=["report"])
    plan = _plan(version, version.report["extract"])
    file_name = f"data-{timezone.now():%Y%m%d%H%M%S%f}.duckdb"
    path = version.directory / file_name
    try:
        summary = _write_file(path, version, plan, extract.read(version))
    except Exception:
        _remove(path)
        raise
    _save(version, plan, summary, file_name)
    logger.info(
        "userdata: собрана версия %s: рядов %s, значений %s, %.2f с",
        version.pk,
        len(plan),
        summary["values"],
        time.perf_counter() - started,
    )


# --- Ряды -----------------------------------------------------------------------------------------


def _plan(version: DatasetVersion, report: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Ряды набора с описанием показателя: из таблицы, свёртки (сумма по разрезу, месяцы
    в год) и пересчёты каждого из них (на жителей и км², в ценах года, Россия = 100, темп,
    доля). Ряды показателя идут подряд, пересчёт — сразу за своим рядом.
    """
    described = {item.name: item for item in indicators.indicators_of(version)}
    grouped: dict[str, list[dict[str, Any]]] = {}
    # Ряды влитых показателей — после рядов тех, в кого влиты: их значения лишь дополняют.
    merged = [
        (index, item)
        for index, item in enumerate(report["series"])
        if indicators.merge_target(described[item["indicator"]], described) is not None
    ]
    own = [
        (index, item)
        for index, item in enumerate(report["series"])
        if not described[item["indicator"]].hidden
        and indicators.merge_target(described[item["indicator"]], described) is None
    ]
    by_code: dict[str, dict[str, Any]] = {}
    for index, item in [*own, *merged]:
        source = described[item["indicator"]]
        indicator = indicators.merge_target(source, described) or source
        slices = [tuple(pair) for pair in item["slices"]]
        code = (
            item["code"]
            if indicator is source
            else naming.series_code(indicator.name, slices, item["period"])
        )
        # Масштаб влитого приводит его к единице таблицы основного, масштаб основного — дальше.
        factor = 1000.0 ** (source.scale + (indicator.scale if indicator is not source else 0))
        if code in by_code:
            by_code[code]["sources"].append((index, len(by_code[code]["sources"]), factor))
            continue
        by_code[code] = {
            "source": index,
            "sources": [(index, 0, factor)],
            "code": code,
            "indicator": indicator.name,
            "break_years": indicator.breaks,
            "title": indicator.title,
            "unit": naming.scaled_unit(indicator.unit or item["unit"], indicator.scale),
            "kind": indicator.kind,
            "base_kind": indicator.kind,
            "polarity": indicator.polarity,
            "slices": slices,
            "period": item["period"],
            "derived": "",
            "base_code": "",
            "members": [],
            "method": "",
        }
        grouped.setdefault(indicator.name, []).append(by_code[code])
    plan: list[dict[str, Any]] = []
    for name, bases in grouped.items():
        indicator = described[name]
        for primary in [*bases, *_folds(indicator, bases)]:
            plan.append(primary)
            plan.extend(_recalculations(indicator, primary))
    # Показатели по формулам — последними: они ссылаются на ряды выше.
    plan.extend(formula_store.plan_items(version))
    derived = sum(1 for item in plan if item["derived"])
    if derived > MAX_DERIVED:
        raise extract.ExtractError(
            _(
                "Пересчётов и свёрток получается %(count)s — больше %(limit)s. Отметьте их "
                "только у нужных показателей."
            )
            % {"count": derived, "limit": MAX_DERIVED}
        )
    prefix = f"u:{version.dataset.code}:"
    for order, item in enumerate(plan):
        item.update(monthly.plan_fields(item))
        item["order"] = order
        item["key"] = prefix + item["code"]
        item["base_key"] = prefix + item["base_code"] if item["base_code"] else ""
        item["member_keys"] = [prefix + code for code in item["members"]]
        item["month_key"] = prefix + item["month_code"] if item["month_code"] else ""
    return plan


def _folds(indicator: indicators.Indicator, bases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Свёртки показателя: сумма по отмеченным разрезам и месяцы в год."""
    folds: list[dict[str, Any]] = []
    for header in indicator.fold_slices:
        siblings = {dict(item["slices"]).get(header, "") for item in bases}
        groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
        for item in bases:
            values = dict(item["slices"])
            # Итог разреза («Всего», «Оба пола») к сумме не добавляется: он её повторил бы.
            if header not in values or recognize.is_total(values[header], siblings):
                continue
            others = tuple(pair for pair in item["slices"] if pair[0] != header)
            groups.setdefault((others, item["period"]), []).append(item)
        for (others, period), members in groups.items():
            if len(members) < MIN_FOLD_MEMBERS:
                continue
            folds.append(
                {
                    **members[0],
                    "source": -1,
                    "sources": [],
                    "code": naming.series_code(indicator.name, others, period) + "-sum",
                    "slices": [*others, (header, SLICE_SUM_VALUE.format(header=header))],
                    "derived": DatasetSeries.Derived.SLICE_SUM.value,
                    "members": [member["code"] for member in members],
                    "method": indicators.MONTHS_SUM,
                }
            )
    if indicator.months:
        folds.extend(_month_folds(indicator, bases))
    return folds


def _month_folds(
    indicator: indicators.Indicator, bases: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Месяцы в год: по ряду на набор значений разрезов; слагаемые — ряды месяцев."""
    method = indicator.months
    months = [f"month:{number}" for number in range(1, 13)]
    wanted = {
        indicators.MONTHS_SUM: months,
        indicators.MONTHS_MEAN: months,
        indicators.MONTHS_DECEMBER: ["month:12"],
        indicators.MONTHS_YTD: ["ytd:12"],
    }[method]
    groups: dict[tuple[Any, ...], dict[str, dict[str, Any]]] = {}
    for item in bases:
        if item["period"] in wanted:
            groups.setdefault(tuple(item["slices"]), {})[item["period"]] = item
    folds = []
    for slices, by_period in groups.items():
        if any(period not in by_period for period in wanted):
            continue
        folds.append(
            {
                **by_period[wanted[0]],
                "source": -1,
                "sources": [],
                "code": naming.series_code(indicator.name, slices, indicators.YEAR_PERIOD) + "-y",
                "title": MONTHS_TITLES[method].format(title=indicator.title),
                "period": indicators.YEAR_PERIOD,
                "derived": DatasetSeries.Derived.MONTHS.value,
                "members": [by_period[period]["code"] for period in wanted],
                "method": indicators.MONTHS_MEAN
                if method == indicators.MONTHS_MEAN
                else indicators.MONTHS_SUM,
            }
        )
    return folds


def _recalculations(
    indicator: indicators.Indicator, primary: dict[str, Any]
) -> list[dict[str, Any]]:
    """Пересчёты ряда таблицы или свёртки: на жителей и км² (суммы) и отмеченные в описании."""
    common = {
        "source": -1,
        "sources": [],
        "members": [],
        "method": "",
        "base_code": primary["code"],
        "base_kind": primary["kind"],
    }
    found = []
    # Запас на начало года делится на численность на 1 января, остальное — на среднегодовую.
    basis = (
        "start"
        if primary["kind"] == semantics.STOCK and semantics.starts_year(indicator.name)
        else "mean"
    )
    if indicator.is_sum:
        for per in indicator.per:
            found.append(
                {
                    **primary,
                    **common,
                    "code": primary["code"] + PER_SUFFIXES[per],
                    "title": f"{primary['title']} {_per_title(per)}",
                    # Единица — с основой пересчёта: «единиц на 100 000 жителей», а не «единиц».
                    "unit": " ".join(part for part in (primary["unit"], _per_title(per)) if part),
                    "kind": indicators.RELATIVE,
                    "derived": per,
                    "per_basis": basis,
                }
            )
    for recalc in indicator.recalc:
        # Индексы цен годовые: в цены года переводятся только годовые значения.
        if recalc == indicators.RECALC_REAL and (
            primary["period"] != indicators.YEAR_PERIOD or indicator.value.fixed_prices
        ):
            continue
        title = RECALC_TITLES[recalc].format(title=primary["title"])
        unit = RECALC_UNITS.get(recalc, primary["unit"])
        if recalc == indicators.RECALC_RUSSIA and semantics.is_additive(primary["kind"]):
            title = primary["title"] + ", к России или сумме регионов"
            unit = "% от базы сравнения"
        found.append(
            {
                **primary,
                **common,
                "code": primary["code"] + RECALC_SUFFIXES[recalc],
                "title": title,
                "unit": unit,
                "kind": primary["kind"]
                if recalc == indicators.RECALC_REAL
                else semantics.DERIVED_TYPES.get(recalc, indicators.RELATIVE),
                "derived": recalc,
            }
        )
    return found


# Разряды денежной единицы: значение на жителя записывается с тем, при котором оно не
# меньше единицы, — «тыс. руб. на жителя», а не «млрд руб. на жителя» с шестью нулями.
ORDERS = ((1e12, "трлн"), (1e9, "млрд"), (1e6, "млн"), (1e3, "тыс."))
_ORDER = re.compile(
    r"^\s*(тыс\.?|тысяч\w*|млн\.?|миллион\w*|млрд\.?|миллиард\w*|трлн\.?|триллион\w*)\s+(\S.*)$",
    re.IGNORECASE,
)
_ORDER_SIZES = (("тыс", 1e3), ("млн", 1e6), ("миллион", 1e6), ("млрд", 1e9), ("миллиард", 1e9))


def per_person(unit: str, middle: float | None) -> tuple[float, str]:
    """
    Множитель и единица пересчёта на жителя: «млрд руб.» при середине 0,0003 на жителя —
    множитель 10⁶ и «тыс. руб. на жителя».
    """
    match = _ORDER.match(unit or "")
    size, base = 1.0, (unit or "").strip()
    if match:
        word = match[1].casefold()
        size = next((value for prefix, value in _ORDER_SIZES if word.startswith(prefix)), 1e12)
        base = match[2].strip()
    in_base = (middle or 0.0) * size
    order, label = next(((value, name) for value, name in ORDERS if in_base >= value), (1.0, ""))
    return size / order, " ".join(part for part in (label, base, _per_title("per1")) if part)


def _per_person_order(connection: duckdb.DuckDBPyConnection, plan: list[dict[str, Any]]) -> None:
    """Выбрать множитель и единицу рядов «на жителя» по их значениям; план — заново."""
    middles = dict(connection.execute(PER_PERSON_MIDDLE_SQL).fetchall())
    bases = {item["key"]: item for item in plan}
    for item in plan:
        if item["derived"] != DatasetSeries.Derived.PER_1.value:
            continue
        base = bases.get(item["base_key"], {})
        item["factor"], item["unit"] = per_person(base.get("unit", ""), middles.get(item["key"]))
    connection.register("plan", _plan_frame(plan))


def _per_title(per: str) -> str:
    """Подпись пересчёта в названии ряда — по-русски: название ряда хранится как в таблице."""
    with translation.override("ru"):
        return str(DatasetSeries.Derived(per).label)


# --- Файл набора -------------------------------------------------------------------------------


def _write_file(
    path: Path, version: DatasetVersion, plan: list[dict[str, Any]], raw: pa.Table
) -> dict[str, Any]:
    """Файл DuckDB со схемой склада, наблюдениями и витринами; вернуть итоги сборки."""
    connection = open_build_file(path)
    try:
        connection.execute(f"SET memory_limit = '{settings.USERDATA_PARSE_MEMORY}'")
        connection.execute("SET threads = 2")
        connection.execute("SET preserve_insertion_order = true")
        connection.execute(SCHEMA.read_text(encoding="utf-8"))
        load_territories(connection)
        connection.register("raw", raw)
        connection.register("plan", _plan_frame(plan))
        connection.register("sources", _sources_frame(plan))
        territories, years = exclusions(version.recipe)
        connection.register(
            "excluded_territories",
            pd.DataFrame({"territory_code": pd.Series(territories, dtype=str)}),
        )
        connection.register(
            "excluded_years", pd.DataFrame({"year": pd.Series(years, dtype="int64")})
        )
        connection.register("nested", _nested_frame())
        connection.register("choices", pd.DataFrame({"absent_zero": [absent_is_zero(version)]}))
        connection.register("zero_sources", _zero_sources_frame(version))
        connection.execute(FACTS_SQL)
        alone_missing = [row[0] for row in connection.execute(ALONE_MISSING_SQL).fetchall()]
        alone_conflict = [row[0] for row in connection.execute(ALONE_CONFLICT_SQL).fetchall()]
        _derive(connection, plan)
        formula_errors = _formulas(connection, version, plan)
        _dimensions(connection, version, plan)
        connection.execute(OBSERVATIONS_SQL)
        changes = _vintage(connection, version, plan)
        _months(connection, version)
        connection.execute(OUTSIDE_SQL)
        marts.build_coverage(connection)
        marts.build_stats(connection)
        marts.build_ranks(connection)
        summary = _summary(connection)
        summary["alone_missing"] = alone_missing
        summary["alone_conflict"] = alone_conflict
        summary["formula_errors"] = formula_errors
        row = connection.execute("SELECT count(*) FROM user_excluded").fetchone()
        summary["excluded"] = int(row[0]) if row else 0
        summary["changes"] = changes
        connection.execute("DROP TABLE facts")
        connection.executemany(
            "INSERT INTO meta_build VALUES (?, ?)",
            [
                ["dataset", str(version.dataset.public_id)],
                ["version", str(version.number)],
                ["parser_version", str(version.parser_version)],
                ["built_at", timezone.now().isoformat()],
            ],
        )
        connection.execute("CHECKPOINT")
    finally:
        connection.close()
    return summary


def _derive(connection: duckdb.DuckDBPyConnection, plan: list[dict[str, Any]]) -> None:
    """
    Свёртки, затем пересчёты рядов таблицы и свёрток. Название ряда «в ценах года»
    получает свой год — последний год ряда, за который есть индексы цен.
    """
    derived = {item["derived"] for item in plan if item["derived"]}
    folds = _folds_frame(plan)
    if not folds.empty:
        connection.register("folds", folds)
        connection.execute(FOLD_SQL)
    if derived & set(PER_FACTORS):
        connection.register("population", _population_frame())
        if DatasetSeries.Derived.PER_1.value in derived:
            _per_person_order(connection, plan)
        connection.execute(POPULATION_INPUTS_SQL)
        if DatasetSeries.Derived.PER_100000.value in derived:
            _population_examples(connection, plan)
        connection.execute(PER_CAPITA_SQL)
    if DatasetSeries.Derived.PER_KM2.value in derived:
        connection.register("areas", _areas_frame())
        connection.execute(PER_AREA_SQL)
    if indicators.RECALC_REAL in derived:
        connection.register("cpi", _cpi_frame(connection))
        connection.execute(REAL_TARGET_SQL)
        years = dict(connection.execute(REAL_YEARS_SQL).fetchall())
        for item in plan:
            if item["derived"] == indicators.RECALC_REAL and years.get(item["key"]):
                base = item["title"].removesuffix(" в ценах последнего года")
                item["title"] = f"{base} в ценах {int(years[item['key']])} года"
        connection.execute(REAL_SQL)
    if derived & {indicators.RECALC_RUSSIA, indicators.RECALC_SHARE}:
        connection.execute(SUBJECTS_SQL)
        if indicators.RECALC_RUSSIA in derived:
            connection.execute(RUSSIA_SQL, {"country": COUNTRY_CODE})
            _russia_bases(connection, plan)
        if indicators.RECALC_SHARE in derived:
            connection.execute(SHARE_SQL)
    if indicators.RECALC_GROWTH in derived:
        connection.execute(GROWTH_SQL)


def _population_examples(connection: duckdb.DuckDBPyConnection, plan: list[dict[str, Any]]) -> None:
    """Сохранить охват и одну подстановку для проверки расчёта на 100 тысяч жителей."""
    from apps.warehouse.duckdb_client import warehouse_generation

    rows = connection.execute(
        """SELECT i.series_key, count(*), count(*) FILTER (WHERE population > 0),
                  first(struct_pack(territory := t.name_ru, year := i.year, value := i.value,
                      base_year := base_year, population := population, basis := actual_basis,
                      result := i.value / nullif(population, 0) * factor)
                      ORDER BY i.year DESC, i.territory_code)
                      FILTER (WHERE population > 0)
           FROM population_inputs i JOIN dim_territory t USING (territory_code)
           WHERE derived = 'per100000' AND t.level = 'region' AND NOT t.is_aggregate
           GROUP BY i.series_key"""
    ).fetchall()
    generation = warehouse_generation()
    by_key = {item["key"]: item for item in plan}
    for key, total, matched, sample in rows:
        by_key[key]["population_check"] = {
            "total": total,
            "matched": matched,
            "sample": sample,
            "generation": generation,
        }


def _store_reference(item: dict[str, Any], cohorts: dict[int, set[str]]) -> None:
    """Сохранить фактическую базу по годам и границы её смены."""
    item["reference_cohorts"] = {y: sorted(codes) for y, codes in cohorts.items()}
    changes = {y for before, y in pairwise(sorted(cohorts)) if cohorts[y] != cohorts[before]}
    item["break_years"] = sorted(changes.union(item.get("break_years", ())))


def _russia_bases(connection: duckdb.DuckDBPyConnection, plan: list[dict[str, Any]]) -> None:
    """Строка России или полный состав регионов, давших базу пересчёта за год."""
    by_key = {item["key"]: item for item in plan if item["derived"] == indicators.RECALC_RUSSIA}
    rows = connection.execute(
        """SELECT f.series_key, f.year, list(f.territory_code)
           FROM facts AS f JOIN dim_territory AS t USING (territory_code)
           WHERE f.series_key IN (SELECT unnest(?)) AND f.value IS NOT NULL
           AND (f.territory_code = ? OR (t.level = 'region' AND NOT t.is_aggregate))
           GROUP BY 1, 2""",
        [list(by_key), COUNTRY_CODE],
    ).fetchall()
    bases: dict[str, dict[int, set[str]]] = {}
    for key, year, codes in rows:
        bases.setdefault(key, {})[year] = {COUNTRY_CODE} if COUNTRY_CODE in codes else set(codes)
    for key, cohorts in bases.items():
        _store_reference(by_key[key], cohorts)


def _formulas(
    connection: duckdb.DuckDBPyConnection, version: DatasetVersion, plan: list[dict[str, Any]]
) -> dict[str, str]:
    """
    Показатели по формулам — по порядку: формула видит ряды таблицы, их пересчёты и формулы
    выше. Ряды других таблиц — только того же владельца; формула, которую не посчитать,
    остаётся без значений, причина — в отчёте сборки.
    """
    items = [item for item in plan if item["derived"] == DatasetSeries.Derived.FORMULA]
    if not items:
        return {}
    planned = {item["key"]: item for item in plan}
    own_keys = set(planned)
    territories = {
        str(code): bool(subject)
        for code, subject in connection.execute(
            "SELECT territory_code, level = 'region' AND NOT is_aggregate FROM dim_territory "
            "ORDER BY 1"
        ).fetchall()
    }
    errors: dict[str, str] = {}
    districts = formula_store.territory_districts()
    recipes = {row["code"]: row for row in version.recipe.get("formulas", [])}
    for item in items:
        try:
            _check_formula_period(item, planned)
            _refresh_catalog_units(item, planned)
            tree = formulas.parse(item["expression"])
            keys = formulas.keys_of(item["expression"])
            inputs = _formula_inputs(connection, version, keys, own_keys)
            missing = [key for key in keys if key not in inputs]
            if missing:
                names = ", ".join(f"«{item['labels'].get(key, key)}»" for key in missing)
                raise formulas.FormulaError(
                    _("Нет значений показателей: %(names)s.") % {"names": names}
                )
            outcome = formulas.evaluate(tree, inputs, territories, districts)
        except formulas.FormulaError as error:
            errors[item["code"]] = str(error)
            continue
        recipe = recipes[item["code"]]
        recipe.update(expression=item["expression"], unit=item["unit"])
        if formula_store.uses_reference_cohort(item.get("operation", ""), item["expression"]):
            cohorts = formula_store.reference_cohorts(outcome.rows, territories)
            _store_reference(item, cohorts)
        connection.register(
            "formula_rows",
            pd.DataFrame(outcome.rows, columns=["territory_code", "year", "value"]),
        )
        connection.execute(
            "INSERT INTO facts SELECT ?, territory_code, CAST(year AS INTEGER), value, 0, 2 "
            "FROM formula_rows ORDER BY territory_code, year",
            [item["key"]],
        )
        connection.unregister("formula_rows")
        if outcome.warnings:
            errors[item["code"]] = " ".join(outcome.warnings)
    return errors


def _refresh_catalog_units(item: dict[str, Any], planned: dict[str, dict[str, Any]]) -> None:
    """Сверить масштаб сохранённой каталожной формулы с единицами исходных рядов."""
    code = item.get("operation")
    if code not in {"structuralshift", "subsistence", "russiadeviation", "districtdeviation"}:
        return
    params = item["parameters"]
    values = operations.Values()
    if code == "structuralshift":
        if not all(params.get(field) for field in ("parts", "b", "first", "last")):
            return
        values.lists["parts"] = params["parts"]
        values.series["b"] = params["b"]
        values.numbers = {field: int(params[field]) for field in ("first", "last")}
    elif params.get("a"):
        values.series["a"] = params["a"]
    else:
        return
    keys = [*values.series.values(), *values.lists.get("parts", [])]
    for key in keys:
        if key in planned:
            source = planned[key]
            values.info[key] = operations.Info(
                key, source["title"], source["unit"], kind=source["kind"]
            )
        elif info := operations.info_of(key):
            values.info[key] = info
        else:
            raise formulas.FormulaError(_("Часть структуры удалена из таблицы."))
    if code == "structuralshift":
        problem = semantics.parts_reason(
            [values.info[key].type for key in keys], [values.info[key].unit for key in keys]
        )
        if problem:
            raise formulas.FormulaError(problem)
    outputs = operations.BY_CODE[code].outputs
    assert outputs is not None
    rebuilt = outputs(values)[0]
    item["expression"] = rebuilt.expression
    if code.endswith("deviation") and item["unit"] == values.unit("a"):
        item["unit"] = rebuilt.unit


def _check_formula_period(item: dict[str, Any], planned: dict[str, dict[str, Any]]) -> None:
    """Проверить выбранный интервал по описанию рядов текущей версии."""
    operation = item.get("operation")
    if operation not in {"annualrate", "between", "lq", "shiftshare", "structuralshift"}:
        return
    params = item["parameters"]
    keys = [*params.get("parts", []), params.get("a"), params.get("b")]
    periods = set()
    for key in keys:
        if not key:
            continue
        if key in planned:
            source = planned[key]
            period = source["period"]
            breaks = source.get("break_years", ())
        elif info := operations.info_of(key):
            period, breaks = info.period, info.break_years
        else:
            continue
        if operation == "lq":
            item["break_years"] = sorted(set(item.get("break_years", ())).union(breaks))
        periods.add(period)
        if operation != "lq" and params.get("first") and params.get("last"):
            for year in breaks:
                if int(params["first"]) < year <= int(params["last"]):
                    raise formulas.FormulaError(
                        _("Период пересекает смену методики в %(year)s году.") % {"year": year}
                    )
    if operation in {"shiftshare", "structuralshift"} and len(periods) > 1:
        raise formulas.FormulaError(_("Выберите отрасли за один и тот же период года."))
    if operation == "lq" and len(periods) > 1:
        raise formulas.FormulaError(_("Выберите отрасль и итог за один и тот же период года."))


def _formula_inputs(
    connection: duckdb.DuckDBPyConnection,
    version: DatasetVersion,
    keys: list[str],
    own_keys: set[str],
) -> dict[str, formula_store.Rows]:
    """Значения рядов формулы: этой сборки, файлов других своих таблиц и склада."""
    inputs: dict[str, formula_store.Rows] = {}
    own = [key for key in keys if key in own_keys]
    if own:
        for key, code, year, value in connection.execute(
            "SELECT series_key, territory_code, year, value FROM facts "
            "WHERE series_key IN (SELECT unnest(?)) ORDER BY 1, 2, 3",
            [own],
        ).fetchall():
            inputs.setdefault(str(key), []).append((str(code), int(year), value))
    others: dict[str, list[str]] = {}
    for key in keys:
        if key not in own_keys and routing.is_user_key(key):
            others.setdefault(routing.dataset_code(key), []).append(key)
    if others:
        dataset = version.dataset
        for table in (
            formula_store.siblings(dataset)
            .filter(code__in=list(others))
            .select_related("current_version")
        ):
            inputs.update(formula_store.table_rows(table.current_version, others[table.code]))
    official = [key for key in keys if key not in own_keys and not routing.is_user_key(key)]
    inputs.update(formula_store.official_rows(official))
    return inputs


def _vintage(
    connection: duckdb.DuckDBPyConnection, version: DatasetVersion, plan: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """
    Выпуск этой версии и выпуски прежних, витрина пересмотров; вернуть различия с прежней
    версией (или ``None`` у первой).
    """
    edition = edition_code(version.number)
    _history(connection, version)
    count, first, last = connection.execute(
        "SELECT count(*), min(year), max(year) FROM facts AS f JOIN plan AS p USING (series_key) "
        "WHERE p.derived = '' AND f.value IS NOT NULL"
    ).fetchone() or (0, None, None)
    uploaded = timezone.localtime(version.created_at)
    connection.execute(
        "INSERT INTO dim_edition VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, 'version', ?)",
        [
            edition,
            version.dataset.title,
            version.file_name[:200],
            uploaded.year,
            int(count or 0),
            first,
            last,
            f"{version.number} · {uploaded:%d.%m.%Y}",
            uploaded.date(),
            version.number,
        ],
    )
    connection.execute(VINTAGE_SQL, {"edition": edition, "edition_year": uploaded.year})
    build_revisions(connection)
    previous = version.previous
    if previous is None:
        return None
    return _changes(connection, version, previous, plan)


def _changes(
    connection: duckdb.DuckDBPyConnection,
    version: DatasetVersion,
    previous: DatasetVersion,
    plan: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Различия выпуска версии с выпуском прежней: значения, ряды, территории и годы."""
    base = edition_code(previous.number)
    edition = edition_code(version.number)
    known = connection.execute(
        "SELECT count(*) FROM dim_edition WHERE edition_code = ?", [base]
    ).fetchone()
    if not known or not known[0]:
        return None
    changed, added, removed, median, large = connection.execute(
        CHANGES_SQL, {"base": base, "edition": edition}
    ).fetchone() or (0, 0, 0, None, 0)
    primary = {item["code"]: item for item in plan if not item["derived"]}
    before = {
        record.code: record
        for record in previous.series.filter(derived="").only("code", "title", "slices", "period")
    }

    def present(column: str, code: str) -> set[Any]:
        return {row[0] for row in connection.execute(PRESENT_SQL[column], [code]).fetchall()}

    territories = present("territory_code", base), present("territory_code", edition)
    years = present("year", base), present("year", edition)
    return {
        "base": previous.number,
        "changed": int(changed or 0),
        "added": int(added or 0),
        "removed": int(removed or 0),
        "median": float(median) if median is not None else None,
        "large": int(large or 0),
        "new_series": [
            naming.full_title(item["title"], item["slices"], item["period"])
            for code, item in primary.items()
            if code not in before
        ],
        "gone_series": [
            naming.full_title(record.title, record.slices, record.period)
            for code, record in before.items()
            if code not in primary
        ],
        "new_territories": sorted(territories[1] - territories[0]),
        "gone_territories": sorted(territories[0] - territories[1]),
        "new_years": sorted(int(year) for year in years[1] - years[0]),
        "gone_years": sorted(int(year) for year in years[0] - years[1]),
    }


def edition_code(number: int) -> str:
    """Выпуск версии таблицы в ``fact_vintage``."""
    return f"v{number}"


def _history(connection: duckdb.DuckDBPyConnection, version: DatasetVersion) -> None:
    """
    Перенести выпуски прежних версий: из своего прежнего файла сборки (пересборка) или из
    файла версии, на которой основана эта. Файлы читаются через соединения слоя рядов:
    второе соединение с открытым процессом файлом DuckDB не открывается.
    """
    candidates = [version, version.previous] if version.previous_id else [version]
    for owner in candidates:
        if owner is None or not owner.data_file or owner.data_path is None:
            continue
        if not owner.data_path.exists():
            continue
        source = DataSource(path=owner.data_path, generation=f"u{owner.pk}-{owner.data_file}")
        reader = dataset_connection(source)
        rows = reader.sql(HISTORY_VINTAGE_SQL, params=[version.number]).to_arrow_table()
        editions = reader.sql(HISTORY_EDITIONS_SQL, params=[version.number]).to_arrow_table()
        connection.register("history_vintage", rows)
        connection.register("history_editions", editions)
        connection.execute("INSERT INTO fact_vintage SELECT * FROM history_vintage")
        connection.execute("INSERT INTO dim_edition SELECT * FROM history_editions")
        connection.unregister("history_vintage")
        connection.unregister("history_editions")
        return


def _months(connection: duckdb.DuckDBPyConnection, version: DatasetVersion) -> None:
    """Слой месяцев для вида «По месяцам»: значения рядов периодов внутри года."""
    connection.execute(MONTHS_SQL)
    count, first, last = connection.execute(
        "SELECT count(*), min(year), max(year) FROM fact_month"
    ).fetchone() or (0, None, None)
    if not count:
        return
    connection.execute(
        "INSERT INTO dim_edition VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, NULL, NULL, 0)",
        [
            monthly.EDITION,
            version.dataset.title,
            version.dataset.title,
            int(last),
            int(count),
            int(first),
            int(last),
            version.file_name[:100],
        ],
    )


def _plan_frame(plan: list[dict[str, Any]]) -> pd.DataFrame:
    """Ряды для запросов сборки: номер ряда таблицы, ключ, вид, пересчёт и его основа."""
    return pd.DataFrame(
        {
            "source": [int(item["source"]) for item in plan],
            "series_key": [item["key"] for item in plan],
            "kind": [item["kind"] for item in plan],
            "base_kind": [item.get("base_kind", item["kind"]) for item in plan],
            "derived": [item["derived"] for item in plan],
            "break_years": [list(item.get("break_years", ())) for item in plan],
            "base_key": [item["base_key"] for item in plan],
            "factor": [
                float(item.get("factor", PER_FACTORS.get(item["derived"], 0))) for item in plan
            ],
            "month_key": [item.get("month_key", "") for item in plan],
            "month": [int(item.get("month", 0)) for item in plan],
            "month_kind": [item.get("month_kind", "") for item in plan],
            "per_basis": [item.get("per_basis", "mean") for item in plan],
        }
    )


def _sources_frame(plan: list[dict[str, Any]]) -> pd.DataFrame:
    """Ряды таблицы под рядами набора: ключ, номер ряда таблицы, порядок и множитель масштаба."""
    rows = [
        (item["key"], source, priority, factor)
        for item in plan
        for source, priority, factor in item.get("sources", [])
    ]
    return pd.DataFrame(
        {
            "series_key": pd.Series([row[0] for row in rows], dtype=str),
            "source": pd.Series([row[1] for row in rows], dtype="int64"),
            "priority": pd.Series([row[2] for row in rows], dtype="int64"),
            "factor": pd.Series([row[3] for row in rows], dtype="float64"),
        }
    )


def absent_is_zero(version: DatasetVersion) -> bool:
    """Прочерк — «явление отсутствует» (у сумм ноль), если человек не ответил «нет данных»."""
    return version.recipe.get("dashes") != DASHES_MISSING


def _zero_sources_frame(version: DatasetVersion) -> pd.DataFrame:
    """Ряды таблицы показателей, у которых нули человек счёл пропусками."""
    chosen = set(version.recipe.get("zeros") or [])
    series = (version.report.get("extract") or {}).get("series", [])
    sources = [index for index, item in enumerate(series) if item["indicator"] in chosen]
    return pd.DataFrame({"source": pd.Series(sources, dtype="int64")})


def exclusions(recipe: dict[str, Any]) -> tuple[list[str], list[int]]:
    """Регионы и годы, исключённые из расчётов, — из рецепта таблицы."""
    found = recipe.get("exclusions") or {}
    territories = [str(code) for code in found.get("territories") or [] if code]
    years = [int(year) for year in found.get("years") or [] if str(year).isdigit()]
    return territories, years


def _folds_frame(plan: list[dict[str, Any]]) -> pd.DataFrame:
    """Слагаемые свёрток: ряд свёртки, ряд-слагаемое, число слагаемых и способ."""
    rows = [
        (item["key"], member, len(item["member_keys"]), item["method"])
        for item in plan
        for member in item["member_keys"]
    ]
    return pd.DataFrame(rows, columns=["series_key", "member_key", "members", "method"])


def _cpi_frame(connection: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """
    Индекс потребительских цен (% к прошлому году) по территориям таблицы — тот же ряд,
    по которому сайт переводит в цены года денежные показатели основного набора.
    """
    from apps.warehouse.queries import featured_series, series_values

    key = next(
        (
            item.real.index
            for item in featured_series()
            if item.real is not None and item.real.method == CPI_METHOD
        ),
        None,
    )
    codes = [
        row[0]
        for row in connection.execute(
            "SELECT DISTINCT territory_code FROM facts ORDER BY 1"
        ).fetchall()
    ]
    values = series_values([key], codes).get(key, {}) if key else {}
    rows = [
        (code, int(year), float(value))
        for code, years in values.items()
        for year, value in years.items()
        if value is not None
    ]
    return pd.DataFrame(rows, columns=["territory_code", "year", "cpi"])


def _nested_frame() -> pd.DataFrame:
    """Итоги с автономными округами: итог, область без округов, округ, число округов."""
    rows = [
        (total, matching.NESTED_PARENTS[total], member, len(members))
        for total, members in matching.NESTED_MEMBERS.items()
        for member in members
    ]
    return pd.DataFrame(rows, columns=["total", "alone", "member", "members"])


def _population_frame() -> pd.DataFrame:
    """
    Численность по складу: основа («mean» — среднегодовая, «start» — на 1 января),
    территория, год, численность. Территории без численности на 1 января берут среднегодовую.
    """
    from apps.warehouse.queries.sources import population_start_table, population_table

    mean = population_table()
    start = population_start_table()
    rows = [
        (
            basis,
            code,
            int(year),
            float(value),
            "start" if basis == "start" and code in start else "mean",
        )
        for basis, table in (("mean", mean), ("start", {**mean, **start}))
        for code, years in table.items()
        for year, value in years.items()
    ]
    return pd.DataFrame(
        rows, columns=["basis", "territory_code", "year", "population", "actual_basis"]
    )


def _areas_frame() -> pd.DataFrame:
    """Площадь территорий справочника, км²."""
    from apps.catalog.models import Territory

    rows = Territory.objects.exclude(area_km2=None).values_list("code", "area_km2")
    return pd.DataFrame(
        [(code, float(area)) for code, area in rows if area is not None],
        columns=["territory_code", "area"],
    )


def _dimensions(
    connection: duckdb.DuckDBPyConnection, version: DatasetVersion, plan: list[dict[str, Any]]
) -> None:
    """Раздел, показатели, единицы и ряды набора; подписи из таблицы — как есть."""
    connection.execute(
        "INSERT INTO dim_section VALUES (?, ?, ?, NULL, ?, ?)",
        [SECTION_CODE, version.dataset.title, version.dataset.title, 0, len(plan)],
    )
    indicator_codes: dict[str, str] = {}
    units: dict[tuple[str, str], str] = {}
    series_rows = []
    for item in plan:
        indicator_code = indicator_codes.setdefault(
            item["title"], f"u:{version.dataset.code}:i{len(indicator_codes) + 1}"
        )
        unit_code = units.setdefault((item["unit"], item["kind"]), f"u{len(units) + 1}")
        with translation.override("ru"):
            subsection_ru = naming.subsection(item["slices"], item["period"])
        with translation.override("en"):
            subsection_en = naming.subsection(item["slices"], item["period"])
        title = item["title"]
        series_rows.append(
            {
                "series_key": item["key"],
                "indicator_code": indicator_code,
                "section_code": SECTION_CODE,
                "unit_code": unit_code,
                "indicator_name_ru": title,
                "indicator_name_en": None,
                "subsection_ru": subsection_ru or None,
                "subsection_en": subsection_en or None,
                "has_subsection": bool(subsection_ru),
                "full_title_ru": f"{title} — {subsection_ru}" if subsection_ru else title,
                "full_title_en": f"{title} — {subsection_en}" if subsection_en else None,
                "polarity": item["polarity"],
                "source_code": None,
            }
        )
    indicators_frame = pd.DataFrame(
        [(code, title) for title, code in indicator_codes.items()],
        columns=["indicator_code", "name_ru"],
    )
    units_frame = pd.DataFrame(
        [
            (code, unit, "absolute" if semantics.is_additive(kind) else "rate")
            for (unit, kind), code in units.items()
        ],
        columns=["unit_code", "name", "kind"],
    )
    series_frame = pd.DataFrame(series_rows)
    connection.register("new_indicators", indicators_frame)
    connection.register("new_units", units_frame)
    connection.register("new_series", series_frame)
    connection.execute(
        f"""
        INSERT INTO dim_indicator (indicator_code, name_ru, section_code)
        SELECT indicator_code, name_ru, '{SECTION_CODE}' FROM new_indicators;
        INSERT INTO dim_unit (unit_code, source_name, name_ru, short_name_ru, kind)
        SELECT unit_code, name, name, name, kind FROM new_units;
        INSERT INTO dim_series SELECT * FROM new_series;
        """  # noqa: S608 — в текст подставлена только константа раздела
    )
    for name in ("new_indicators", "new_units", "new_series"):
        connection.unregister(name)


# --- Итоги ------------------------------------------------------------------------------------


def _summary(connection: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    """Число значений, субъектов, годы и точность по рядам; итог по рядам таблицы."""
    per_series: dict[str, dict[str, Any]] = {}
    for key, valued, regions, first, last, integral, middle in connection.execute(
        SUMMARY_SQL
    ).fetchall():
        per_series[str(key)] = {
            "values": int(valued),
            "regions": int(regions),
            "first_year": first,
            "last_year": last,
            "precision": _precision(integral, middle),
        }
    total = connection.execute(TOTAL_SQL).fetchone() or (0, 0, None, None)
    return {
        "series": per_series,
        "values": int(total[0] or 0),
        "regions": int(total[1] or 0),
        "first_year": total[2],
        "last_year": total[3],
    }


def _precision(integral: bool | None, middle: float | None) -> int:
    """Знаков после запятой: у целых — ноль, иначе по середине ряда, как у рядов склада."""
    if integral or middle is None:
        return 0
    if middle >= LARGE_VALUE_THRESHOLD:
        return 0
    return 1 if middle >= SMALL_VALUE_THRESHOLD else 2


def _save(
    version: DatasetVersion, plan: list[dict[str, Any]], summary: dict[str, Any], file_name: str
) -> None:
    """Ряды версии, итоги сборки и новый файл; прежние файлы сборки удаляются."""
    records = []
    for item in plan:
        found = summary["series"].get(item["key"], {})
        records.append(
            DatasetSeries(
                version=version,
                code=item["code"],
                indicator=item["indicator"][:300],
                title=item["title"][:300],
                unit=item["unit"][:120],
                kind=item["kind"],
                polarity=item["polarity"],
                precision=found.get("precision", 1),
                slices=[list(pair) for pair in item["slices"]],
                period=item["period"],
                derived=item["derived"],
                base_code=item["base_code"],
                order=item["order"],
                values_count=found.get("values", 0),
                regions_count=found.get("regions", 0),
                first_year=found.get("first_year"),
                last_year=found.get("last_year"),
            )
        )
    previous = version.data_file
    with transaction.atomic():
        DatasetSeries.objects.filter(version=version).delete()
        DatasetSeries.objects.bulk_create(records)
        version.refresh_from_db(fields=["report"])
        version.report = {
            **version.report,
            "build": {
                "alone_missing": summary["alone_missing"],
                "alone_conflict": summary["alone_conflict"],
                "formula_errors": summary["formula_errors"],
                "population_checks": {
                    i["code"]: i["population_check"] for i in plan if "population_check" in i
                },
                "reference_cohorts": {
                    i["code"]: i["reference_cohorts"] for i in plan if "reference_cohorts" in i
                },
                "reference_breaks": {
                    i["code"]: i["break_years"] for i in plan if "reference_cohorts" in i
                },
                "excluded": summary.get("excluded", 0),
            },
        }
        if summary["changes"] is not None:
            version.report["changes"] = summary["changes"]
        version.data_file = file_name
        version.state = DatasetVersion.State.BUILT
        version.error = ""
        version.values_count = summary["values"]
        version.series_count = len(records)
        version.regions_count = summary["regions"]
        version.first_year = summary["first_year"]
        version.last_year = summary["last_year"]
        version.save()
        Dataset.objects.filter(pk=version.dataset_id).update(state=Dataset.State.READY)
    if previous and previous != file_name:
        _remove(version.directory / previous)
    # Собранная новая версия становится текущей; лишние старые версии уходят.
    from .renew import promote

    promote(version)
    from .services import update_size

    update_size(version.dataset)
    # Таблицы, формулы которых ссылаются на эту, считаются по её новым значениям.
    formula_store.rebuild_dependents(version.dataset)


def _remove(path: Path) -> None:
    """Удалить файл сборки; занятый другим процессом (Windows) удалит очистка позже."""
    close_dataset(path)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.info("userdata: файл %s занят, удалится при очистке", path.name)
