"""
Проверки настроек графиков: подписи у концов линий, выделенная линия, общий базовый год.
"""

from __future__ import annotations

import pytest

from apps.analytics.charts import contribution_option, lag_option, matrix_option, scatter_fit_option
from apps.analytics.core.correlation import Correlation
from apps.compare.panel import _base_year, _palette_indices, _rebased
from apps.core import chart_layout as layout
from apps.core.charts import bump_option, timeline_option

pytestmark = pytest.mark.unit

YEARS = [2019, 2020, 2021, 2022]


def test_lag_keeps_years_without_a_coefficient() -> None:
    """Нулевой сдвиг остаётся на оси, даже если коэффициент не рассчитан."""
    option = lag_option(
        [
            {"lag": 0, "year": 2023, "correlation": None},
            {"lag": 1, "year": 2022, "correlation": Correlation(0.231, 0.1, 85)},
        ],
        2023,
    )
    assert option["xAxis"]["data"] == ["0", "1"]
    assert option["lagReadout"]["years"] == [2023, 2022]
    assert option["lagReadout"]["targetYear"] == 2023
    assert option["series"][0]["data"] == [None, 0.231]


def test_scatter_window_preserves_the_complete_series() -> None:
    """Границы приближения хранятся отдельно от всех точек графика."""
    points = [{"name": str(value), "x": value, "y": value} for value in range(19)]
    points.append({"name": "Выброс", "x": 10_000, "y": 20})
    option = scatter_fit_option(points)
    focus = option["scatterWindow"]
    assert focus == {
        "x": {"min": 2, "max": 17},
        "y": {"min": 2, "max": 17},
        "count": 16,
        "total": 20,
    }
    assert option["series"][0]["data"][-1]["value"] == [10_000, 20]


def line(name: str, values: list[float | None], **flags: object) -> dict[str, object]:
    """Собрать описание линии для проверок."""
    return {"name": name, "values": values, **flags}


def data_series(option: dict) -> list[dict]:
    """Отобрать ряды данных, отбросив служебные ряды коридора."""
    return [entry for entry in option["series"] if entry.get("triggerLineEvent")]


def test_index_uses_a_separate_colour_for_every_component() -> None:
    """У девятого и следующих показателей цвет не повторяется."""
    components = [{"label": str(index), "values": [1]} for index in range(12)]
    option = contribution_option(["Москва"], components)
    assert option["color"] == [f"var(--series-{n})" for n in range(1, 13)]


def test_aggregates_do_not_displace_selected_regions() -> None:
    """Добавление страны и округа не меняет цвет регионов относительно рейтинга."""
    indices = _palette_indices(["RU", "FD-CFO", "RU-BRY", "RU-KLU"])
    assert indices == {"RU-BRY": 0, "RU-KLU": 1, "FD-CFO": 2}


def test_rank_and_timeline_keep_selection_styles() -> None:
    """Сортировка по месту и разрыв линии сохраняют цвет и форму маркера."""
    lines = [line(str(i), [1, 2, 3, 4], primary=True, palette_index=i) for i in range(8)]
    timeline = timeline_option(YEARS, [dict(item, break_indices={2}) for item in lines])
    ranking = bump_option(YEARS, list(reversed(lines)), max_rank=8)
    styles = {
        item["name"]: (item["lineStyle"]["color"], item["symbol"]) for item in ranking["series"]
    }
    assert len({symbol for _, symbol in styles.values()}) == len(lines)
    for part in data_series(timeline):
        assert styles[part["name"]] == (part["lineStyle"]["color"], part["symbol"])


class TestEndLabels:
    """Подписи у концов линий вместо легенды."""

    def test_legend_is_off(self) -> None:
        """
        Легенда не показывается.

        Легенда заставляет переводить взгляд от линии к образцу цвета и обратно,
        а на четырёх и более рядах — ещё и удерживать в памяти, какой оттенок чей.
        """
        option = timeline_option(YEARS, [line("Москва", [1, 2, 3, 4])])
        assert option["legend"]["show"] is False

    def test_every_line_is_labelled_at_its_end(self) -> None:
        """Каждая линия данных подписана своим названием."""
        option = timeline_option(YEARS, [line("Москва", [1, 2, 3, 4]), line("Тула", [4, 3, 2, 1])])
        for entry in data_series(option):
            assert entry["endLabel"]["show"] is True
            assert entry["endLabel"]["formatter"] == "{a}"

    def test_field_leaves_room_for_the_labels(self) -> None:
        """Поле графика сужается справа: иначе подпись уходит за холст."""
        option = timeline_option(YEARS, [line("Москва", [1, 2, 3, 4])])
        assert option["grid"]["right"] == layout.END_LABEL_BAND

    def test_labels_are_pushed_apart_when_they_meet(self) -> None:
        """
        Сошедшиеся подписи разводятся по вертикали.

        У субъектов с близкими значениями концы линий приходятся на одну точку,
        и без разведения подписи легли бы одна на другую.
        """
        option = timeline_option(YEARS, [line("Москва", [1, 2, 3, 4])])
        assert data_series(option)[0]["labelLayout"] == {"moveOverlap": "shiftY"}

    def test_labels_can_be_turned_off(self) -> None:
        """На графике размером с плитку подписи не поместятся и отключаются."""
        option = timeline_option(YEARS, [line("Москва", [1, 2, 3, 4])], end_labels=False)
        assert "endLabel" not in data_series(option)[0]
        assert option["grid"]["right"] != layout.END_LABEL_BAND

    def test_ranking_movement_is_labelled_too(self) -> None:
        """График движения позиций подписывается тем же способом."""
        option = bump_option(YEARS, [line("Москва", [1, 1, 2, 2], primary=True)], max_rank=85)
        assert option["legend"]["show"] is False
        assert option["series"][0]["endLabel"]["show"] is True

    def test_rank_axis_marks_first_tens_and_last(self) -> None:
        """Ось мест — первое место, круглые десятки и последнее, без сетки."""
        from apps.core.charts import rank_ticks

        option = bump_option(YEARS, [line("Москва", [3, 2, 2, 1], primary=True)], max_rank=85)
        assert option["yAxis"]["axisLabel"]["customValues"] == rank_ticks(85)
        assert rank_ticks(85) == [1, 10, 20, 30, 40, 50, 60, 70, 80, 85]
        # Десяток вплотную к последнему месту не ставится: подписи налезли бы.
        assert rank_ticks(83) == [1, 10, 20, 30, 40, 50, 60, 70, 83]

    def test_label_takes_the_colour_of_its_line(self) -> None:
        """Цвет подписи задан явно — текстовой ступенью цвета своей линии, без обводки."""
        option = timeline_option(YEARS, [line("Москва", [1, 2, 3, 4]), line("Тула", [4, 3, 2, 1])])
        for index, entry in enumerate(data_series(option)):
            assert entry["lineStyle"]["color"] == layout.palette_colour(index)
            assert entry["endLabel"]["color"] == layout.palette_ink(index)
            assert entry["endLabel"]["textBorderWidth"] == 0

    def test_country_and_named_colours_label_themselves(self) -> None:
        """
        У линии с заданным цветом подпись набирается им же, а текстовая ступень
        берётся из описания линии.
        """
        option = timeline_option(
            YEARS,
            [
                line(
                    "Середина регионов",
                    [1, 2, 3, 4],
                    colour="var(--accent)",
                    ink="var(--accent-ink)",
                ),
                line("Россия", [2, 2, 2, 2], country=True),
            ],
        )
        median, country = data_series(option)
        assert median["endLabel"]["color"] == "var(--accent-ink)"
        assert country["endLabel"]["color"] == country["lineStyle"]["color"]

    def test_corridor_keeps_the_colours_of_the_lines(self) -> None:
        """Добавление коридора оставляет прежний цвет региона и подписи."""
        option = timeline_option(
            YEARS,
            [line("Москва", [1, 2, 3, 4])],
            corridor={"lower": [0, 0, 0, 0], "band": [1, 1, 1, 1]},
        )
        first = data_series(option)[0]
        assert first["lineStyle"]["color"] == layout.palette_colour(0)
        assert first["endLabel"]["color"] == layout.palette_ink(0)


class TestHighlight:
    """Выделенная линия и приглушённое окружение."""

    def test_primary_line_is_thicker_and_on_top(self) -> None:
        """Выделенная линия толще остальных и рисуется поверх них."""
        option = timeline_option(
            YEARS, [line("Тула", [1, 2, 3, 4], primary=True), line("Москва", [4, 3, 2, 1])]
        )
        primary, other = data_series(option)
        assert primary["lineStyle"]["width"] > other.get("lineStyle", {}).get("width", 2)
        assert primary["z"] > 0

    def test_muted_line_fades_but_stays_visible(self) -> None:
        """
        Линия окружения приглушается, но не исчезает.

        Она и нужна для сравнения: без неё нельзя отличить особенность субъекта
        от общей для страны тенденции.
        """
        option = timeline_option(YEARS, [line("Россия", [1, 2, 3, 4], muted=True)])
        entry = data_series(option)[0]
        assert 0 < entry["lineStyle"]["opacity"] < 1

    def test_muted_label_fades_less_than_its_line(self) -> None:
        """
        Подпись приглушается слабее линии.

        На тёмной теме надпись в четыре десятых силы уже неразличима, тогда как
        линия ещё видна.
        """
        option = timeline_option(YEARS, [line("Россия", [1, 2, 3, 4], muted=True)])
        entry = data_series(option)[0]
        assert entry["endLabel"]["opacity"] > entry["lineStyle"]["opacity"]

    def test_lines_answer_to_a_click(self) -> None:
        """
        Щелчок ловится всей линией, а не только её точкой.

        Точка на линии имеет пять точек в поперечнике: попасть в неё указателем
        труднее, чем в саму линию.
        """
        option = timeline_option(YEARS, [line("Москва", [1, 2, 3, 4])])
        assert option["series"][0]["triggerLineEvent"] is True


class TestCorridor:
    """Коридор межквартильного размаха."""

    def test_corridor_is_drawn_behind_the_lines(self) -> None:
        """Полоса коридора идёт в наборе первой, то есть под линиями."""
        option = timeline_option(
            YEARS,
            [line("Тула", [2, 3, 4, 5])],
            corridor={"lower": [1, 1, 2, 2], "band": [2, 3, 3, 4]},
        )
        assert option["series"][0]["stack"] == "corridor"
        assert option["series"][1]["stack"] == "corridor"
        assert option["series"][2]["name"] == "Тула"

    def test_corridor_is_not_labelled(self) -> None:
        """Служебные ряды коридора не подписываются, не попадают в легенду и не ловят щелчок."""
        option = timeline_option(
            YEARS,
            [line("Тула", [2, 3, 4, 5])],
            corridor={"lower": [1, 1, 2, 2], "band": [2, 3, 3, 4]},
        )
        for entry in option["series"][:2]:
            assert "endLabel" not in entry
            assert "triggerLineEvent" not in entry


class TestBreakMarks:
    """Отметки разрывов сопоставимости."""

    def test_mark_is_labelled_with_the_year_only(self) -> None:
        """
        Отметка подписывается годом.

        Название вида разрыва библиотека печатала вдоль вертикальной черты,
        и надпись пересекала график сверху донизу поверх самих линий.
        """
        option = timeline_option(
            YEARS,
            [line("Тула", [1, 2, 3, 4])],
            breaks=[{"year": 2021, "label": "Изменение круга наблюдаемых объектов"}],
        )
        mark = option["series"][0]["markLine"]
        assert mark["data"][0]["name"] == "2021"
        assert mark["label"]["rotate"] == 0

    def test_kind_of_break_is_kept_for_the_tooltip(self) -> None:
        """Что именно изменилось, остаётся доступным в подсказке отметки."""
        option = timeline_option(
            YEARS,
            [line("Тула", [1, 2, 3, 4])],
            breaks=[{"year": 2021, "label": "Изменение круга наблюдаемых объектов"}],
        )
        assert option["series"][0]["markLine"]["data"][0]["value"].startswith("Изменение")


class TestChosenYear:
    """Отметка года, выбранного на рабочей поверхности."""

    def test_year_is_marked_on_the_time_axis(self) -> None:
        """
        Выбранный год отмечен чертой.

        Карта, рейтинг и таблица показывают именно его, и по графику должно быть
        видно, какому месту во времени они отвечают.
        """
        option = timeline_option(YEARS, [line("Тула", [1, 2, 3, 4])], year_mark=2021)
        marks = [item["xAxis"] for item in option["series"][0]["markLine"]["data"]]
        assert marks == ["2021"]

    def test_mark_is_not_labelled(self) -> None:
        """
        Отметка года не подписывается.

        Тот же год написан делением оси прямо под чертой, и вторая надпись
        легла бы поверх первой.
        """
        option = timeline_option(YEARS, [line("Тула", [1, 2, 3, 4])], year_mark=2021)
        assert option["series"][0]["markLine"]["data"][0]["label"]["show"] is False

    def test_mark_lives_beside_the_breaks(self) -> None:
        """Отметка года не вытесняет отметки разрывов: они об одном и том же графике."""
        option = timeline_option(
            YEARS,
            [line("Тула", [1, 2, 3, 4])],
            breaks=[{"year": 2020, "label": "Изменение методики"}],
            year_mark=2022,
        )
        marks = [item["xAxis"] for item in option["series"][0]["markLine"]["data"]]
        assert marks == ["2020", "2022"]

    def test_no_mark_without_a_year(self) -> None:
        """Без выбранного года и без разрывов отметок на графике нет."""
        option = timeline_option(YEARS, [line("Тула", [1, 2, 3, 4])])
        assert "markLine" not in option["series"][0]


class TestBumpHighlight:
    """Места по годам: все линии серые, цветные — выделенные."""

    LINES = [
        line("Москва", [1, 1, 2, 1], label="МСК", primary=True),
        line("Санкт-Петербург", [2, 2, 1, 2], label="СПБ"),
    ]

    def test_selected_line_is_coloured_thicker_and_on_top(self) -> None:
        """
        Выбранная территория — цветом, толще и поверх остальных.

        Линии рейтинга пересекаются чаще прочих, и среди 85 серых выделенная терялась бы.
        """
        option = bump_option(YEARS, self.LINES, max_rank=8)
        primary, other = option["series"][0], option["seriesTemplate"]
        assert primary["lineStyle"]["color"] == layout.palette_colour(0)
        assert primary["lineStyle"]["width"] > other["lineStyle"]["width"]
        assert primary["z"] > other["z"]

    def test_surroundings_are_grey_until_pointed_at(self) -> None:
        """
        Окружение серое; под указателем линия получает цвет и подпись. Оформление серых —
        одним образцом: у ряда только имя, значения и подпись (85 повторов раздували страницу).
        """
        option = bump_option(YEARS, self.LINES, max_rank=8)
        other, template = option["series"][1], option["seriesTemplate"]
        assert other == {
            "name": "Санкт-Петербург",
            "data": [2, 2, 1, 2],
            "seriesTemplate": True,
            "endLabel": {"formatter": "СПБ"},
        }
        assert template["lineStyle"]["color"] == "var(--border-strong)"
        assert template["endLabel"]["show"] is False
        assert template["emphasis"]["lineStyle"]["color"] != template["lineStyle"]["color"]
        assert template["emphasis"]["endLabel"]["show"] is True

    def test_line_is_named_in_full_and_labelled_short(self) -> None:
        """В подсказке — полное название, у конца линии — сокращение."""
        primary = bump_option(YEARS, self.LINES, max_rank=8)["series"][0]
        assert primary["name"] == "Москва"
        assert primary["endLabel"]["formatter"] == "МСК"
        assert primary["endLabel"]["fontWeight"] == "bold"


class TestRebasing:
    """Приведение к базовому году в сравнении территорий."""

    def test_base_is_the_earliest_year_known_to_everyone(self) -> None:
        """Базовым становится самый ранний год, известный всем линиям."""
        lines = [
            {"values": [None, 10.0, 20.0, 30.0]},
            {"values": [5.0, 10.0, 15.0, 20.0]},
        ]
        assert _base_year(YEARS, lines) == 2020

    def test_no_common_year_gives_no_base(self) -> None:
        """Без общего года приводить не от чего."""
        lines = [{"values": [1.0, None]}, {"values": [None, 1.0]}]
        assert _base_year([2019, 2020], lines) is None

    def test_zero_cannot_be_a_base(self) -> None:
        """Ноль базой не бывает: деление на него не определено."""
        lines = [{"values": [0.0, 10.0]}, {"values": [5.0, 10.0]}]
        assert _base_year([2019, 2020], lines) == 2020

    def test_base_year_becomes_a_hundred(self) -> None:
        """В базовом году все линии сходятся в сотне."""
        rebased = _rebased({"name": "Тула", "values": [50.0, 75.0, 100.0]}, [1, 2, 3], 1)
        assert rebased["values"] == [100.0, 150.0, 200.0]

    def test_gaps_survive_rebasing(self) -> None:
        """Пропуск остаётся пропуском: пересчитывать нечего."""
        rebased = _rebased({"name": "Тула", "values": [50.0, None, 100.0]}, [1, 2, 3], 1)
        assert rebased["values"][1] is None

    def test_other_properties_are_kept(self) -> None:
        """Признаки линии — ориентир, выделение — приведение не теряет."""
        rebased = _rebased({"name": "Россия", "values": [50.0, 100.0], "country": True}, [1, 2], 1)
        assert rebased["country"] is True
        assert rebased["name"] == "Россия"


class TestCorrelationMatrix:
    """Матрица парных связей — нижний треугольник."""

    LABELS = ["ВРП на душу населения", "Уровень бедности", "Численность населения"]
    KEYS = ["a:00", "b:00", "c:00"]

    def cells(self) -> list[dict[str, object]]:
        """Ячейки нижнего треугольника: значимая связь, незначимая и не рассчитанная."""
        return [
            {"x": 0, "y": 1, "value": -0.68, "significant": True},
            {"x": 0, "y": 2, "value": 0.12, "significant": False},
            {"x": 1, "y": 2, "value": None, "significant": False},
        ]

    def option(self) -> dict[str, object]:
        """Собрать матрицу с выбором пары щелчком."""
        return matrix_option(
            self.LABELS, self.KEYS, self.cells(), pick={"x": "#pair-x", "y": "#pair-y"}
        )

    def test_axes_carry_short_names_without_empty_row_and_column(self) -> None:
        """
        По осям — краткие названия; пустые первая строка и последний столбец треугольника
        на осях не стоят.
        """
        option = self.option()
        assert option["xAxis"]["data"] == self.LABELS[:-1]
        assert option["yAxis"]["data"] == self.LABELS[1:]
        assert option["xAxis"]["axisLabel"]["overflow"] == "truncate"

    def test_unconfirmed_link_is_grey_and_without_number(self) -> None:
        """Незначимая связь — серой клеткой без числа, вне шкалы цвета."""
        option = self.option()
        significant, quiet = option["series"]
        assert len(significant["data"]) == 1
        assert len(quiet["data"]) == 1
        assert quiet["data"][0]["label"] == {"show": False}
        assert option["visualMap"]["seriesIndex"] == 0

    def test_cell_opens_its_pair(self) -> None:
        """Клетка знает свою пару: по горизонтали — столбец, по вертикали — строка."""
        option = self.option()
        assert option["pick"] == {"x": "#pair-x", "y": "#pair-y"}
        assert option["series"][0]["data"][0]["pick"] == ["a:00", "b:00"]

    def test_tooltip_and_label_are_ready_text(self) -> None:
        """Подсказка и подпись клетки приходят готовыми, число — с запятой."""
        cell = self.option()["series"][0]["data"][0]
        tooltip = cell["tooltip"]["formatter"]
        assert "{" not in tooltip
        assert self.LABELS[0] in tooltip and self.LABELS[1] in tooltip
        assert "0,68" in tooltip
        assert cell["label"]["formatter"].replace("−", "-").endswith("0,68")

    def test_colour_scale_has_no_draggable_handles(self) -> None:
        """У шкалы цвета нет ползунков: их подписи наезжали на названия под матрицей."""
        assert self.option()["visualMap"]["calculable"] is False


class TestTerritoryLinks:
    """Связь линий графика с территориями."""

    def test_lines_name_their_territories(self) -> None:
        """Соответствие «линия — код территории» приходит вместе с настройками."""
        option = timeline_option(
            YEARS,
            [line("Москва", [1, 2, 3, 4], code="RU-MOW")],
        )
        assert option["territories"] == {"Москва": "RU-MOW"}

    def test_ranking_movement_carries_the_same_link(self) -> None:
        """График движения позиций связан с таблицей так же."""
        option = bump_option(YEARS, [line("Москва", [1, 1, 2, 1], code="RU-MOW")], max_rank=8)
        assert option["territories"] == {"Москва": "RU-MOW"}

    def test_lines_without_territories_declare_nothing(self) -> None:
        """
        Пустого соответствия не бывает.

        У графика мер неравенства линии — это меры, и раздел, сообщающий о связи
        с территориями, утверждал бы связь, которой нет.
        """
        option = timeline_option(YEARS, [line("Коэффициент Джини", [1, 2, 3, 4])])
        assert "territories" not in option

    def test_surroundings_stay_visible_under_the_pointer(self) -> None:
        """Приглушение при наведении задано явно: своё у библиотеки почти скрывает окружение."""
        option = timeline_option(YEARS, [line("Москва", [1, 2, 3, 4], code="RU-MOW")])
        blur = data_series(option)[0]["blur"]
        assert blur["lineStyle"]["opacity"] == layout.BLUR_OPACITY
        assert blur["lineStyle"]["opacity"] > 0.1


class TestStructureAndWaterfall:
    """Структура по регионам и водопад вкладов."""

    def test_structure_stacks_parts_to_a_hundred(self) -> None:
        """Каждая часть — отрезок одной стопки; цвета — по порядку палитры рядов."""
        from apps.core.charts import structure_option

        option = structure_option(
            ["Россия", "Тверская область"],
            [{"name": "A", "shares": [70.0, 60.0]}, {"name": "B", "shares": [30.0, 40.0]}],
        )
        assert {entry["stack"] for entry in option["series"]} == {"share"}
        assert [entry["itemStyle"]["color"] for entry in option["series"]] == [
            "var(--series-1)",
            "var(--series-2)",
        ]
        assert option["xAxis"]["max"] == 100

    def test_waterfall_bars_hang_between_levels(self) -> None:
        """Итоги — от нуля, вклад — между уровнями до и после, цвет по знаку."""
        from apps.core.charts import waterfall_option

        steps = [
            {"name": "2018", "start": 0, "end": 100.0, "total": True, "label": "100"},
            {"name": "A", "start": 100.0, "end": 90.0, "total": False, "label": "−10"},
            {"name": "B", "start": 90.0, "end": 95.0, "total": False, "label": "+5"},
            {"name": "2022", "start": 0, "end": 95.0, "total": True, "label": "95"},
        ]
        option = waterfall_option(steps)
        bases, bars = option["series"][0]["data"], option["series"][1]["data"]
        assert bases == [0, 90.0, 90.0, 0]
        assert [bar["value"] for bar in bars] == [100.0, 10.0, 5.0, 95.0]
        assert bars[1]["itemStyle"]["color"] == "var(--rank-down)"
        assert bars[2]["itemStyle"]["color"] == "var(--rank-up)"

    def test_waterfall_axis_not_from_zero_keeps_bars_inside(self) -> None:
        """Ось не с нуля: итог начинается у её начала, а не за краем сетки."""
        from apps.core.charts import waterfall_option

        steps = [
            {"name": "2018", "start": 0, "end": 17000.0, "total": True, "label": ""},
            {"name": "A", "start": 17000.0, "end": 16500.0, "total": False, "label": ""},
            {"name": "2022", "start": 0, "end": 16500.0, "total": True, "label": ""},
        ]
        option = waterfall_option(steps, low=10000.0)
        bases, bars = option["series"][0]["data"], option["series"][1]["data"]
        assert option["xAxis"]["min"] == 10000.0
        assert bases == [10000.0, 16500.0, 10000.0]
        assert [bar["value"] for bar in bars] == [7000.0, 500.0, 6500.0]


def test_requested_spark_keeps_calendar_and_method_breaks() -> None:
    """Указанный интервал длиннее миниатюры, ноль и пропуски остаются на оси."""
    from apps.core.charts import annual_spark

    spark = annual_spark(
        [{"year": 2001, "value": 0}, {"year": 2024, "value": 10}, {"year": 2025, "value": 11}],
        [2025],
        period=(2001, 2025),
    )
    assert spark is not None
    assert (spark["start"], spark["end"]) == (2001, 2025)
    assert spark["path"].count("M") == 3
    assert spark["breaks"] == [2025]
