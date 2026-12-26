"""Карта и распределение используют шкалу и исходные строки холста."""

import io

import pytest
from PIL import Image

from apps.exports.reports.base import ReportDocument, Section
from apps.exports.reports.map_picture import picture
from apps.exports.reports.map_report import _classes, _comparison

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("distribution", [True, False])
def test_picture_uses_all_intervals_and_no_data(distribution: bool) -> None:
    context = {
        "rows": [
            {
                "tile_x": i,
                "tile_y": 0,
                "code": f"A{i}",
                "abbreviation": str(i),
                "selected": i == 0,
                "light_label": False,
                "mapped": value,
                "colour": "--scale-seq-3",
            }
            for i, value in enumerate([1, 2, 3, None])
        ],
        "intervals": [
            {"lower": 1, "upper": 2, "count": 1, "colour": "--scale-seq-3"},
            {"lower": 2, "upper": 3, "count": 2, "colour": "--scale-seq-5"},
        ],
        "tile_grid": {"columns": 4, "rows": 1},
        "mode": "tiles",
        "no_data_count": 1,
    }
    image = Image.open(io.BytesIO(picture(context, distribution=distribution, decimals=2)))
    assert image.format == "PNG"
    assert image.width > image.height
    assert sum(row["count"] for row in _classes(context, 2).rows) == 3


def test_change_preserves_year_order_and_missing_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "apps.exports.reports.map_report.series_values_by_territory",
        lambda key, year: [{"territory_code": "AA", "value": -1}],
    )
    section = Section()
    doc = ReportDocument("Проверка", calculation={"series": "A", "year": 2020})
    context = {
        "compare_year": 2023,
        "rows": [
            {"name": "Первый", "code": "AA", "value": 0, "mapped": -1},
            {"name": "Второй", "code": "BB", "value": 4, "mapped": None},
        ],
    }
    _comparison(section, doc, context, 2)
    table = section.tables[0]
    assert [c.key for c in table.columns] == ["name", "2020", "2023", "difference"]
    assert table.rows[0]["2020"] == 0 and table.rows[0]["2023"] == -1
    assert table.rows[1]["difference"] is None
