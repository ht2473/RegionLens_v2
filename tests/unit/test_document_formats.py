"""Единое представление источников, рисунков и таблиц в файлах отчёта."""

from __future__ import annotations

import io
import json
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook
from PIL import Image

from apps.exports.renderers import render
from apps.exports.reports.base import COLUMN_NUMBER, Column, ReportDocument, Section, Table

pytestmark = pytest.mark.unit


def _document() -> ReportDocument:
    table = Table(
        title="Москва / Россия",
        note="Значения в год",
        columns=[
            Column("territory", "Регион"),
            Column("2021", "2021", COLUMN_NUMBER),
            Column("2022", "2022", COLUMN_NUMBER),
            Column("2023", "2023", COLUMN_NUMBER),
        ],
        rows=[
            {"territory": "А", "2021": 1.234567890123, "2022": 2, "2023": 4},
            {"territory": "Б", "2021": 0, "2022": None, "2023": -5},
        ],
        breaks=[2023],
        row_breaks=[[2023], []],
    )
    return ReportDocument(
        title="Название",
        sections=[Section(heading="Таблицы", tables=[table])],
        meta=[("Источник", "Сборник")],
        summary="Итог",
    )


def test_archive_keeps_all_tables_and_precision() -> None:
    document = _document()
    document.sections.append(
        Section(
            tables=[
                Table(columns=[Column("name", "Объект")], rows=[{"name": "=A1"}], title="../Другое")
            ]
        )
    )
    with ZipFile(io.BytesIO(render(document, "zip"))) as archive:
        manifest = json.loads(archive.read("metadata.json"))
        assert [x["file"] for x in manifest["tables"]] == ["table-01.csv", "table-02.csv"]
        assert manifest["tables"][0]["row_breaks"] == [[2023], []]
        assert "Сборник" in archive.read("README.txt").decode()
        assert b"1.234567890123" in archive.read("table-01.csv")
        assert b"'=A1" in archive.read("table-02.csv")


def test_native_excel_chart_preserves_breaks_and_blank_values() -> None:
    content = render(_document(), "xlsx")
    book = load_workbook(io.BytesIO(content))
    assert book.worksheets[1]["C5"].value is None
    assert book.worksheets[1]["B5"].value == 0
    helper = book.worksheets[2]
    assert helper["B1"].data_type == "f"
    assert helper["D1"].value is None and helper["C2"].value is None
    assert helper["D2"].data_type == "f"
    with ZipFile(io.BytesIO(content)) as archive:
        chart = archive.read("xl/charts/chart1.xml")
        assert b"lineChart" in chart
        assert chart.count(b"<ser>") == 3


def test_word_has_chart_and_editable_table() -> None:
    with ZipFile(io.BytesIO(render(_document(), "docx"))) as archive:
        text = archive.read("word/document.xml").decode()
        assert "<w:tblHeader" in text
        assert "Итог" in text and "Сборник" in text
        assert "2021" in text and "2023" in text
        assert archive.read("word/media/image1.png").startswith(b"\x89PNG")


def test_section_images_and_plain_tables_survive_without_script() -> None:
    image = io.BytesIO()
    Image.new("RGB", (24, 18)).save(image, format="PNG")
    table = Table(
        columns=[Column("name", "Группа"), Column("n", "Число", COLUMN_NUMBER)],
        rows=[{"name": f"Группа {i}", "n": i} for i in range(8)],
    )
    document = ReportDocument(
        title="Обзор",
        brief=True,
        sections=[Section(images=[image.getvalue()], captions=["Карта"], tables=[table])],
    )
    html = render(document, "html").decode()
    assert "Карта" in html and "data:image/png;base64," in html
    assert "Группа 4" in html and "Группа 5" not in html
    assert '"periods": []' in html
    assert render(document, "pdf").startswith(b"%PDF")
    with ZipFile(io.BytesIO(render(document, "xlsx"))) as archive:
        assert archive.read("xl/media/image1.png") == image.getvalue()
    with ZipFile(io.BytesIO(render(document, "docx"))) as archive:
        assert archive.read("word/media/image1.png") == image.getvalue()


def test_brief_keeps_selected_year_and_limits_the_printed_rows() -> None:
    document = _document()
    table = document.tables[0]
    table.columns.extend(Column(str(year), str(year), COLUMN_NUMBER) for year in range(2024, 2031))
    table.initial_period = "2024"
    document.brief = True
    html = render(document, "html").decode()
    data = html.split('<script id="data" type="application/json">')[1].split("</script>")[0]
    assert json.loads(data)[0]["tables"][0]["periods"] == ["2022", "2023", "2024", "2025", "2026"]
    assert table.columns[-1].title == "2030"
