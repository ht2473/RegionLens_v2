"""
Миниатюры сохранённого: карта, линии, столбики или точки — по виду.

Значения и классы — из тех же выборок, что у страниц. Карты используют компактную
схему регионов, графики — SVG без подписей. Если вида или данных нет, используется значок.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import duckdb
from django.core.cache import cache
from django.http import Http404, HttpRequest, QueryDict

from apps.catalog.indicator import describe_series
from apps.catalog.selectors import resolve_series, resolve_year
from apps.compare.panel import BASIS_INDEX, SPAN_COMPARABLE, timeline_breaks
from apps.maps.cartogram import SYMBOL_RADIUS, symbol_radius
from apps.maps.panel import MARKS_AUTO, MARKS_SYMBOLS, build_values, resolve_marks, resolve_mode
from apps.rankings.panel import first_at_smallest
from apps.surface.state import SurfaceState, resolve_state
from apps.warehouse.duckdb_client import WarehouseNotBuiltError
from apps.warehouse.queries import (
    COUNTRY_CODE,
    ranked_years,
    ranking_table,
    series_values,
)

if TYPE_CHECKING:
    from apps.userdata.models import Study

# Плитка картограммы: шаг сетки и сторона квадрата в единицах чертежа.
TILE_STEP = 10
TILE_SIZE = 9
# Наибольший круг занимает одну клетку, малый должен быть различим на миниатюре.
THUMB_SYMBOL_RADIUS = TILE_SIZE / 2
THUMB_MIN_SYMBOL_RADIUS = 0.75
# Поле линий, столбиков и точек: пропорции окна миниатюры в плитке.
WIDTH = 200
HEIGHT = 64
PAD = 4
# Точки распределения: столбцов и сторона точки.
DOT_BINS = 40
DOT = 3
# Сколько регионов линиями: как у сравнения на странице динамики.
LINES = 3
# Раскладка плиток хранится час: справочник меняется редко.
TILES_CACHE_KEY = "workspace:thumb-tiles"
TILES_CACHE_SECONDS = 3600

# Чего нет в складе или в файле набора — миниатюра становится значком.
_UNAVAILABLE = (WarehouseNotBuiltError, duckdb.Error, Http404, LookupError, ValueError)


@dataclass(frozen=True, slots=True)
class Thumb:
    """Миниатюра: значок или чертёж из путей (класс оформления, путь)."""

    kind: str
    icon: str = ""
    width: int = WIDTH
    height: int = HEIGHT
    paths: tuple[tuple[str, str], ...] = ()
    period: tuple[int, int] | None = None
    bands: tuple[tuple[str, str], ...] = ()
    circles: tuple[tuple[float, float, float, bool], ...] = ()


def icon_thumb(icon: str) -> Thumb:
    """Миниатюра-значок."""
    return Thumb(kind="icon", icon=icon)


def _tiles() -> dict[str, tuple[int, int]]:
    """Клетки плиточной картограммы субъектов: код → (столбец, строка)."""
    found = cache.get(TILES_CACHE_KEY)
    if found is None:
        from apps.catalog.models import Territory

        found = {
            code: (x, y)
            for code, x, y in Territory.objects.comparable()
            .filter(tile_x__isnull=False, tile_y__isnull=False)
            .values_list("code", "tile_x", "tile_y")
        }
        cache.set(TILES_CACHE_KEY, found, TILES_CACHE_SECONDS)
    return found


def _squares(cells: Iterable[tuple[int, int]]) -> str:
    """Путь квадратов клеток."""
    return "".join(
        f"M{x * TILE_STEP} {y * TILE_STEP}h{TILE_SIZE}v{TILE_SIZE}h-{TILE_SIZE}z" for x, y in cells
    )


def _grid_size(tiles: dict[str, tuple[int, int]]) -> tuple[int, int]:
    """Ширина и высота сетки в единицах чертежа."""
    columns = max(x for x, _y in tiles.values()) + 1
    rows = max(y for _x, y in tiles.values()) + 1
    return columns * TILE_STEP, rows * TILE_STEP


def map_thumb(request: HttpRequest, state: SurfaceState) -> Thumb | None:
    """Миниатюра карты с теми же значениями, классами и способом изображения."""
    tiles = _tiles()
    if not tiles or state.series is None or state.year is None:
        return None
    context = build_values(request, state, include_scale_options=False)
    rows = context["rows"]
    valued = [row for row in rows if row["mapped"] is not None and row["code"] in tiles]
    if not valued:
        return None
    style, _possible = resolve_marks(
        rows,
        resolve_mode(request.GET.get("mode")),
        context["compare_year"],
        request.GET.get("marks") or MARKS_AUTO,
        absolute=describe_series(state.series).absolute,
    )
    width, height = _grid_size(tiles)
    if style == MARKS_SYMBOLS:
        highest = max(row["mapped"] for row in rows if row["mapped"] is not None)
        circles = []
        for row in valued:
            if row["mapped"] <= 0:
                continue
            x, y = tiles[row["code"]]
            radius = max(
                THUMB_MIN_SYMBOL_RADIUS,
                symbol_radius(row["mapped"], highest) * THUMB_SYMBOL_RADIUS / SYMBOL_RADIUS,
            )
            circles.append(
                (
                    x * TILE_STEP + TILE_SIZE / 2,
                    y * TILE_STEP + TILE_SIZE / 2,
                    round(radius, 2),
                    row["selected"],
                )
            )
        if not circles:
            return None
        return Thumb(
            kind="symbols",
            width=width,
            height=height,
            paths=(("land", _squares(tiles.values())),),
            circles=tuple(circles),
        )
    cells_by_colour = defaultdict(list)
    for row in valued:
        if row["colour"]:
            cells_by_colour[row["colour"]].append(tiles[row["code"]])
    filled = {cell for cells in cells_by_colour.values() for cell in cells}
    paths = [
        ("none", _squares(cell for cell in tiles.values() if cell not in filled)),
        ("chosen", _squares(tiles[code] for code in state.codes if code in tiles)),
    ]
    bands = tuple((colour, _squares(cells)) for colour, cells in cells_by_colour.items())
    return Thumb(kind="map", width=width, height=height, paths=_present(paths), bands=bands)


def region_thumb(code: str) -> Thumb | None:
    """Плиточная картограмма с отмеченным регионом."""
    tiles = _tiles()
    if code not in tiles:
        return None
    width, height = _grid_size(tiles)
    paths = [
        ("land", _squares(cell for other, cell in tiles.items() if other != code)),
        ("region", _squares([tiles[code]])),
    ]
    return Thumb(kind="map", width=width, height=height, paths=_present(paths))


def lines_thumb(key: str, chosen: Iterable[str] = ()) -> Thumb | None:
    """Ход ряда у выбранных регионов (до трёх) на фоне России; без выбора — Россия."""
    codes = [code for code in chosen if code != COUNTRY_CODE][:LINES]
    values = series_values([key], [*codes, COUNTRY_CODE]).get(key, {})
    lines = {code: points for code, points in values.items() if len(points) > 1}
    if not lines:
        return None
    years = sorted({year for points in lines.values() for year in points})
    low = min(value for points in lines.values() for value in points.values())
    high = max(value for points in lines.values() for value in points.values())
    span_x = (years[-1] - years[0]) or 1
    span_y = (high - low) or 1

    series = resolve_series(key)
    if series is None or series.key != key:
        return None
    breaks = timeline_breaks(series, list(lines), years)

    def path(code: str) -> str:
        points = lines[code]
        starts = {mark["year"] for mark in breaks if mark.get("code") in (None, code)}
        parts = []
        previous = None
        for year in sorted(points):
            x = PAD + (year - years[0]) / span_x * (WIDTH - 2 * PAD)
            y = HEIGHT - PAD - (points[year] - low) / span_y * (HEIGHT - 2 * PAD)
            # Нулевой отрезок с круглым концом сохраняет отдельное наблюдение.
            joined = previous == year - 1 and year not in starts
            point = f"{x:.1f} {y:.1f}"
            parts.append(f"L{point}" if joined else f"M{point}h0")
            previous = year
        return "".join(parts)

    paths = []
    if COUNTRY_CODE in lines:
        paths.append(("country", path(COUNTRY_CODE)))
    paths.extend(
        (f"line-{index}", path(code)) for index, code in enumerate(codes, 1) if code in lines
    )
    present = _present(paths)
    if not present:
        return None
    return Thumb(kind="lines", paths=present, period=(years[0], years[-1]))


def bars_thumb(request: HttpRequest, state: SurfaceState) -> Thumb | None:
    """Столбики в порядке рейтинга за его фактический год, в выбранном округе."""
    if state.series is None or state.year is None:
        return None
    key = state.series.key
    year = resolve_year(str(state.year), ranked_years(key))
    if year is None:
        return None
    district = request.GET.get("district")
    ascending = first_at_smallest(state.series, request.GET.get("order"))
    rows = [
        row
        for row in ranking_table(key, year, ascending=ascending)
        if not district or row["district_code"] == district
    ]
    if not rows:
        return None
    marked = set(state.codes)
    low = min(0.0, *(row["value"] for row in rows))
    high = max(0.0, *(row["value"] for row in rows))
    span = (high - low) or 1
    baseline = HEIGHT - PAD + low / span * (HEIGHT - 2 * PAD)
    step = (WIDTH - 2 * PAD) / len(rows)
    others: list[str] = []
    picked: list[str] = []
    for index, row in enumerate(rows):
        x = PAD + index * step + step / 2
        top = HEIGHT - PAD - (row["value"] - low) / span * (HEIGHT - 2 * PAD)
        bar = f"M{x:.1f} {baseline:.1f}V{top:.1f}"
        (picked if row["territory_code"] in marked else others).append(bar)
    return Thumb(
        kind="bars", paths=_present([("bar", "".join(others)), ("chosen", "".join(picked))])
    )


def dots_thumb(request: HttpRequest, state: SurfaceState) -> Thumb | None:
    """Распределение точками: регион — точка в столбце своего значения."""
    if state.year is None:
        return None
    context = build_values(request, state, include_scale_options=False)
    rows = [row for row in context["rows"] if row["mapped"] is not None]
    if len(rows) < 2:  # noqa: PLR2004 — разброса по одной точке нет
        return None
    low = min(row["mapped"] for row in rows)
    high = max(row["mapped"] for row in rows)
    span = (high - low) or 1
    heights = [0] * DOT_BINS
    others: list[str] = []
    picked: list[str] = []
    for row in sorted(rows, key=lambda row: row["mapped"]):
        column = min(int((row["mapped"] - low) / span * DOT_BINS), DOT_BINS - 1)
        x = PAD + column * (WIDTH - 2 * PAD) / DOT_BINS
        y = HEIGHT - PAD - (heights[column] + 1) * (DOT + 1)
        heights[column] += 1
        dot = f"M{x:.1f} {max(y, 0):.1f}h{DOT}v{DOT}h-{DOT}z"
        (picked if row["selected"] else others).append(dot)
    return Thumb(
        kind="dots", paths=_present([("dot", "".join(others)), ("chosen", "".join(picked))])
    )


def _present(paths: list[tuple[str, str]]) -> tuple[tuple[str, str], ...]:
    """Только непустые пути."""
    return tuple((name, d) for name, d in paths if d)


_BY_TARGET = {
    "map": map_thumb,
    "rankings": bars_thumb,
    "distribution": dots_thumb,
}


def view_thumb(target: str, parameters: QueryDict, icon: str) -> Thumb:
    """Миниатюра сохранённого вида: по странице и её ряду, иначе значок."""
    if target not in _BY_TARGET and target != "compare":
        return icon_thumb(icon)
    request = HttpRequest()
    setattr(request, "GET", parameters)  # noqa: B010 — тип запроса объявляет GET неизменяемым
    try:
        state = resolve_state(request)
        if target != "compare":
            found = _BY_TARGET[target](request, state)
        elif (
            state.series is not None
            and parameters.get("basis") != BASIS_INDEX
            and parameters.get("span") != SPAN_COMPARABLE
            and not (parameters.get("from") or parameters.get("to"))
        ):
            found = lines_thumb(state.series.key, parameters.getlist("territory"))
        else:
            found = None
    except _UNAVAILABLE:
        found = None
    return found or icon_thumb(icon)


def study_thumb(study: Study, blocks: list[dict[str, Any]]) -> Thumb:
    """Миниатюра первой содержательной карточки с её годом и отмеченными регионами."""
    from apps.userdata import answers
    from apps.userdata.studies import ANSWER, VIEW, card_common
    from apps.userdata.study_cards import card_query

    from .constants import QUERY_TARGETS_BY_CODE

    for block in blocks:
        if block["kind"] == VIEW:
            year, territories = card_common(block, study.year, list(study.territories or []))
            query = card_query(block["parameters"], year=year, territories=territories)
            target = block["target"]
            info = QUERY_TARGETS_BY_CODE.get(target)
            return view_thumb(target, query, info.icon if info else "multiples")
        if block["kind"] == ANSWER:
            icon = answers.ICONS.get(block["question"], "multiples")
            return icon_thumb(icon)
    return icon_thumb("multiples")


def series_thumb(key: str, icon: str = "activity") -> Thumb:
    """Миниатюра ряда — его динамика по России, если она доступна."""
    try:
        found = lines_thumb(key) if key else None
    except _UNAVAILABLE:
        found = None
    return found or icon_thumb(icon)


def territory_thumb(code: str) -> Thumb:
    """Миниатюра региона — его место на плиточной картограмме."""
    return region_thumb(code) or icon_thumb("map-pin")
