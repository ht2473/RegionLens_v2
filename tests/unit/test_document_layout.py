"""Подписи, разрывы и состав печатного документа."""

import pytest
from reportlab.graphics.shapes import Line

from apps.exports.renderers.figures import figure, png
from apps.exports.renderers.overview import publication, transpose
from apps.exports.reports.base import COLUMN_NUMBER, Column, ReportDocument, Section, Table

pytestmark = pytest.mark.unit


def test_series_breaks_are_specific_to_each_region() -> None:
    years = ["2020", "2021", "2022", "2023"]
    table = Table(
        columns=[Column("territory", "Регион"), *(Column(y, y, COLUMN_NUMBER) for y in years)],
        rows=[
            {"territory": "А", "2020": 0, "2021": 1, "2022": 3, "2023": 4},
            {"territory": "Б", "2020": 2, "2021": None, "2022": 0, "2023": 1},
        ],
        breaks=[2023],
        row_breaks=[[2023], []],
    )
    doc = ReportDocument(title="Сравнение", sections=[Section(tables=[table])])
    visual = figure(doc)
    assert visual
    lines = [obj for obj in visual[1].contents if isinstance(obj, Line) and obj.strokeWidth > 1]
    # У первого региона два отрезка до границы, у второго один после пропуска.
    assert len(lines) == 3
    assert lines[-1].x1 == lines[1].x2
    assert png(visual[1]).startswith(b"\x89PNG")
    assert transpose(table).rows[1] == {"year": "2021", "0": 1, "1": None}
    assert doc.row_count == 2


def test_brief_preserves_notes_without_including_the_subset_in_full_report() -> None:
    table = Table(columns=[Column("k", "Код")], rows=[{"k": i} for i in range(8)])
    annex = Table(columns=[], rows=[], note="О методике")
    doc = ReportDocument(title="Отчёт", sections=[Section(tables=[table, annex])], brief=True)
    copy = publication(doc)
    assert copy.row_count == 5
    assert copy.sections[0].paragraphs[-1] == annex.note
    assert len(copy.tables) == 1
    assert doc.row_count == 8
