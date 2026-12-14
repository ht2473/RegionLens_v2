"""
Каталог расчётов своих данных: формула каждой операции разбирается и считается, результаты
сверены с ручным расчётом, применимость к ряду объяснена словами.
"""

from __future__ import annotations

import pytest

from apps.userdata import formulas, operations
from apps.userdata.operations import Info, Values

pytestmark = pytest.mark.unit

TERRITORIES = {"RU": False, "RU-A": True, "RU-B": True}
DISTRICTS = {"RU-A": "FD-1", "RU-B": "FD-1"}
# Отрасли X и Y и их итог T по двум регионам и России за 2019 и 2021 годы.
ROWS: dict[str, list[tuple[str, int, float | None]]] = {
    "u:t:x": [
        ("RU", 2019, 100.0),
        ("RU", 2020, 110.0),
        ("RU", 2021, 120.0),
        ("RU-A", 2019, 10.0),
        ("RU-A", 2020, 12.0),
        ("RU-A", 2021, 15.0),
        ("RU-B", 2019, 30.0),
        ("RU-B", 2021, 30.0),
    ],
    "u:t:y": [
        ("RU", 2019, 300.0),
        ("RU", 2021, 300.0),
        ("RU-A", 2019, 30.0),
        ("RU-A", 2021, 25.0),
        ("RU-B", 2019, 50.0),
        ("RU-B", 2021, 70.0),
    ],
    "u:t:t": [
        ("RU", 2019, 400.0),
        ("RU", 2021, 420.0),
        ("RU-A", 2019, 40.0),
        ("RU-A", 2021, 40.0),
        ("RU-B", 2019, 80.0),
        ("RU-B", 2021, 100.0),
    ],
}
for official in operations.OFFICIAL_INPUTS:
    ROWS[official] = [("RU-A", 2021, 50.0), ("RU-B", 2021, 100.0)]

INFO = {
    "u:t:x": Info("u:t:x", "X", "тыс. человек", is_sum=True, first_year=2019, last_year=2021),
    "u:t:y": Info("u:t:y", "Y", "тыс. человек", is_sum=True, first_year=2019, last_year=2021),
    "u:t:t": Info("u:t:t", "Всего", "тыс. человек", is_sum=True, first_year=2019, last_year=2021),
}


def _values(operation: operations.Operation) -> Values:
    values = Values(info=INFO)
    for item in operation.fields:
        if item.kind == operations.SERIES:
            values.series[item.name] = "u:t:t" if item.name == "b" else "u:t:x"
        elif item.kind == operations.SERIES_LIST:
            values.lists[item.name] = ["u:t:x", "u:t:y"]
        elif item.kind == operations.YEAR:
            values.numbers[item.name] = 2021 if item.name == "last" else 2019
        else:
            values.choices[item.name] = item.choices[0][0]
    return values


def _run(expression: str) -> dict[tuple[str, int], float]:
    outcome = formulas.evaluate(formulas.parse(expression), ROWS, TERRITORIES, DISTRICTS)
    return {(code, year): value for code, year, value in outcome.rows}


@pytest.mark.parametrize(
    "operation",
    [item for item in operations.OPERATIONS if item.outputs],
    ids=lambda item: item.code,
)
def test_every_formula_operation_evaluates(operation: operations.Operation) -> None:
    """Формула операции разбирается и даёт значения; название и единица не пустые."""
    assert operation.outputs is not None
    outputs = operation.outputs(_values(operation))
    assert outputs
    for output in outputs:
        assert output.title
        assert len(output.expression) <= formulas.MAX_LENGTH
        assert _run(output.expression), output.expression


@pytest.mark.parametrize(("scale", "expected"), [("1000", 0.3), ("100000", 30.0)])
def test_group_rate_uses_population_in_thousands(scale: str, expected: float) -> None:
    operation = operations.BY_CODE["pergroup"]
    values = _values(operation)
    values.choices["group_scale"] = scale
    assert operation.outputs is not None
    output = operation.outputs(values)[0]
    assert _run(output.expression)["RU-A", 2021] == pytest.approx(expected)
    assert "детей до 15 лет" in output.unit
    assert ("RU-A", 2019) not in _run(output.expression)


def test_recount_operations_name_existing_recounts() -> None:
    """Пересчёты каталога — те, что умеет сборка."""
    from apps.userdata import build

    known = set(build.PER_SUFFIXES) | set(build.RECALC_SUFFIXES)
    assert set(operations.recount_codes()) <= known


def _single(code: str, **choices: str) -> dict[tuple[str, int], float]:
    operation = operations.BY_CODE[code]
    values = _values(operation)
    values.choices.update(choices)
    assert operation.outputs is not None
    return _run(operation.outputs(values)[0].expression)


def test_change_operations() -> None:
    assert _single("baseyear")[("RU-A", 2021)] == pytest.approx(150)
    assert _single("between")[("RU-A", 2021)] == pytest.approx(50)
    assert _single("between", mode="absolute")[("RU-A", 2021)] == pytest.approx(5)
    assert _single("annualrate")[("RU-A", 2021)] == pytest.approx((1.5**0.5 - 1) * 100)


def test_structure_and_regional_methods() -> None:
    # Коэффициент локализации: (10 / 40) / (100 / 400) = 1.
    assert _single("lq")[("RU-A", 2019)] == pytest.approx(1)
    # Херфиндаль — Хиршман: доли X и Y в итоге A за 2019 — 0,25 и 0,75.
    assert _single("hhi")[("RU-A", 2019)] == pytest.approx((0.25**2 + 0.75**2) * 10000)
    shift = _single("structuralshift")[("RU-A", 2021)]
    # Доли 0,25 → 0,375 и 0,75 → 0,625: квадратичное среднее изменений — 12,5 п. п.
    assert shift == pytest.approx(12.5)


def test_sum_brings_parts_to_the_unit_of_the_first() -> None:
    """«млн руб.» и «тыс. руб.» складываются в миллионах: второе слагаемое делится на 1 000."""
    operation = operations.BY_CODE["sum"]
    values = _values(operation)
    values.info = {
        "u:t:x": Info("u:t:x", "X", "млн руб.", is_sum=True),
        "u:t:y": Info("u:t:y", "Y", "тыс. руб.", is_sum=True),
    }
    assert operation.outputs is not None
    (output,) = operation.outputs(values)
    assert output.unit == "млн руб."
    assert _run(output.expression)[("RU-A", 2019)] == pytest.approx(10 + 30 / 1000)


def test_coverage_expression_is_parts_over_total() -> None:
    """Покрытие итога: сумма частей, деленная на итог; у X и Y из «Всего» — ровно 1."""
    values = _values(operations.BY_CODE["hhi"])
    found = _run(operations.coverage_expression(values))
    assert found[("RU-A", 2019)] == pytest.approx(1)
    assert set(operations.COVERAGE_OPERATIONS) == {"hhi", "structuralshift"}


def test_shift_share_adds_up_to_the_change() -> None:
    """Три части сдвига-доли в сумме дают изменение суммы отраслей региона."""
    operation = operations.BY_CODE["shiftshare"]
    assert operation.outputs is not None
    parts = [_run(item.expression) for item in operation.outputs(_values(operation))]
    for code, change in (("RU-A", (15 + 25) - (10 + 30)), ("RU-B", (30 + 70) - (30 + 50))):
        assert sum(part[(code, 2021)] for part in parts) == pytest.approx(change)


def test_reason_explains_mismatch() -> None:
    relative = Info("k", "Доля", "%", is_sum=False, first_year=2020, last_year=2020, regions=85)
    assert "сумм" in operations.reason(operations.BY_CODE["per1000"], relative)
    assert "один год" in operations.reason(operations.BY_CODE["baseyear"], relative)
    assert "рубл" in operations.reason(operations.BY_CODE["subsistence"], relative)
    yearly = Info("k", "Доход за год", "руб.", is_currency=True, is_rubles=True, regions=85)
    assert "в месяц" in operations.reason(operations.BY_CODE["subsistence"], yearly)
    money = Info(
        "k",
        "Среднемесячный доход",
        "руб.",
        is_currency=True,
        is_rubles=True,
        regions=85,
        monthly=True,
    )
    assert operations.reason(operations.BY_CODE["subsistence"], money) == ""
    index = Info(
        "k",
        "Индекс",
        "% к предыдущему году",
        kind="index",
        first_year=2020,
        last_year=2024,
        regions=85,
    )
    assert "темп" in operations.reason(operations.BY_CODE["growth"], index)
    missing = dict.fromkeys(operations.OFFICIAL_INPUTS, False)
    assert "нет на сайте" in operations.reason(operations.BY_CODE["subsistence"], money, missing)


def test_country_only_indicator_refuses_with_its_reason() -> None:
    """Показатель только по России: у расчёта причина — регионов нет."""
    country = Info("k", "Створы", "шт.", is_sum=True, kind="stock", first_year=2014, last_year=2022)
    assert "только значение по России" in operations.reason(operations.BY_CODE["share"], country)


def _warn(expression: str, **items: Info) -> list[str]:
    return operations.warnings(expression, {item.key: item for item in items.values()})


def test_warnings_about_sums() -> None:
    people = Info("u:t:p", "Население — Всего", "тыс. человек", is_sum=True)
    men = Info("u:t:m", "Население — мужчины", "тыс. человек", is_sum=True)
    share = Info("u:t:s", "Доля пенсионеров", "%")
    persons = Info("u:t:q", "Врачи", "человек", is_sum=True)
    found = _warn("{u:t:p} + {u:t:m}", p=people, m=men)
    assert any("дважды" in item for item in found)
    assert any("относительн" in item for item in _warn("{u:t:p} + {u:t:s}", p=people, s=share))
    assert any(
        "разных единицах" in item for item in _warn("{u:t:p} + {u:t:q}", p=people, q=persons)
    )
    industry = Info("u:t:a", "Добавленная стоимость: промышленность", "млн руб.", is_sum=True)
    trade = Info("u:t:b", "Добавленная стоимость: торговля", "млн руб.", is_sum=True)
    assert any("не ВРП" in item for item in _warn("{u:t:a} + {u:t:b}", a=industry, b=trade))
    # Одна единица, суммы без итога — молча.
    assert _warn("{u:t:a} * 2 + 1", a=industry) == []


def test_warning_about_years() -> None:
    crimes = Info("u:t:c", "Преступления", "единиц", is_sum=True, first_year=2015, last_year=2023)
    children = Info("u:t:k", "Дети", "тыс. человек", is_sum=True, first_year=2023, last_year=2023)
    found = _warn("{u:t:c} / {u:t:k}", c=crimes, k=children)
    assert any("2023–2023" in item for item in found)
    # Сдвиг по годам — деление намеренное.
    assert _warn("{u:t:c} / ВГОДУ({u:t:c}; 2015)", c=crimes) == []


@pytest.mark.parametrize(("start", "end"), [(-100, -121), (0, 121), (100, 0), (100, -121)])
def test_annual_rate_requires_positive_endpoints(start: float, end: float) -> None:
    operation = operations.BY_CODE["annualrate"]
    assert operation.outputs is not None
    formula = operation.outputs(_values(operation))[0].expression
    rows = {"u:t:x": [("RU-A", 2019, start), ("RU-A", 2021, end)]}
    assert not formulas.evaluate(formulas.parse(formula), rows, TERRITORIES, DISTRICTS).rows


@pytest.mark.parametrize(
    ("country_part", "country_total", "expected"),
    [(None, 900, 4 / 3), (10, None, 4 / 3), (0, 400, None), (100, 0, None), (100, 400, 0.8)],
)
def test_lq_uses_one_reference(
    country_part: float | None, country_total: float | None, expected: float | None
) -> None:
    operation = operations.BY_CODE["lq"]
    assert operation.outputs is not None
    formula = operation.outputs(_values(operation))[0].expression
    rows = {
        "u:t:x": [("RU", 2020, country_part), ("RU-A", 2020, 20.0), ("RU-B", 2020, 10.0)],
        "u:t:t": [("RU", 2020, country_total), ("RU-A", 2020, 100.0), ("RU-B", 2020, 100.0)],
    }
    result = formulas.evaluate(formulas.parse(formula), rows, TERRITORIES, DISTRICTS)
    by_code = {c: v for c, y, v in result.rows if y == 2020}
    if expected is None:
        assert not by_code
    else:
        assert by_code["RU-A"] == pytest.approx(expected)


@pytest.mark.parametrize("national", [True, False])
def test_shift_share_complete_reference_and_zero_entry(national: bool) -> None:
    parts = [f"u:abcdefgh:long_sector_code_{i}" for i in range(6)]
    values = Values(lists={"parts": parts}, numbers={"first": 2020, "last": 2021})
    source = {}
    for i, key in enumerate(parts):
        rows = [
            ("RU-A", 2020, 0 if i == 0 else 10),
            ("RU-A", 2021, 5 if i == 0 else 10),
            ("RU-B", 2020, 100),
            ("RU-B", 2021, 115 if i == 0 else 100),
        ]
        if national or i:
            rows += [("RU", 2020, 100), ("RU", 2021, 120 if i == 0 else 100)]
        source[key] = rows
    operation = operations.BY_CODE["shiftshare"]
    assert operation.outputs
    results = []
    for out in operation.outputs(values):
        assert len(out.expression) < formulas.MAX_LENGTH
        computed = formulas.evaluate(formulas.parse(out.expression), source, TERRITORIES)
        results.append(next(v for code, y, v in computed.rows if code == "RU-A" and y == 2021))
    common = 50 * 20 / (600 if national else 650)
    assert results == pytest.approx([common, -common, 5])
    assert sum(results) == pytest.approx(5)


def test_shift_share_needs_positive_reference_start_and_complete_local_endpoints() -> None:
    parts = ["u:t:x", "u:t:y"]
    values = Values(lists={"parts": parts}, numbers={"first": 2020, "last": 2021})
    source = {
        key: [
            ("RU", 2020, 0 if i == 0 else 20),
            ("RU", 2021, 20),
            ("RU-A", 2020, 10),
            ("RU-A", 2021, 20),
            ("RU-B", 2020, 10),
            ("RU-B", 2021, 20),
        ]
        for i, key in enumerate(parts)
    }
    operation = operations.BY_CODE["shiftshare"]
    assert operation.outputs
    trees = [formulas.parse(out.expression) for out in operation.outputs(values)]
    assert all(not formulas.evaluate(t, source, TERRITORIES).rows for t in trees)
    source[parts[0]][0] = ("RU", 2020, 20)
    source[parts[1]].pop()
    for tree in trees:
        assert {c for c, y, v in formulas.evaluate(tree, source, TERRITORIES).rows} == {
            "RU",
            "RU-A",
        }
