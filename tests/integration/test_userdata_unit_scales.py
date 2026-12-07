"""Импорт процентных ячеек и денежные доли от файла до выгрузки."""

from __future__ import annotations

import io
import zipfile
from typing import Any

import pytest
from django.test import Client
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from apps.userdata.models import Dataset, Study
from tests.support.userdata import (
    build,
    describe,
    key_of,
    upload,
    userdata_dir,  # noqa: F401 — изолированный каталог
    version_of,
)

pytestmark = [pytest.mark.integration, pytest.mark.django_db]
REGIONS = ["Москва", "Тверская область", "Курская область", "Белгородская область"]


def _exported(client: Client, dataset: Dataset) -> dict[tuple[str, int], float]:
    response = client.get(reverse("userdata:download", args=[dataset.public_id, "xlsx"]))
    assert response.status_code == 200
    book = load_workbook(io.BytesIO(response.content))
    return {(row[6], row[4]): row[-3] for row in book.active.values if row[1] == "RU-MOW"}


def test_workbook_percent(member_client: Client, warehouse: Any) -> None:
    book = Workbook()
    sheet = book.active
    sheet.append(["Регион", "Показатель", "Единица", "2022", "2023"])
    for region in REGIONS:
        sheet.append([region, "Доля расходов", "%", 0.25, 50])
        sheet[f"D{sheet.max_row}"].number_format = "0.00%"
    stream = io.BytesIO()
    book.save(stream)
    dataset = upload(member_client, "расходы.xlsx", stream.getvalue())
    describe(member_client, dataset)
    assert build(member_client, dataset, kind="relative", per=()).status_code == 302
    exported = _exported(member_client, dataset)
    record = version_of(dataset).series.get(derived="")
    assert record.unit == "%"
    assert exported[record.title, 2022] == 25
    assert exported[record.title, 2023] == 50


def test_saved_share_mixed_units(member_client: Client, warehouse: Any) -> None:
    lines = ["Регион;Показатель;Единица;2022;2023"]
    for region in REGIONS:
        lines.extend(
            [
                f"{region};Отгружено всего;млн руб.;2;2",
                f"{region};Промышленность;тыс. руб.;500;500",
                f"{region};Торговля;тыс. руб.;1500;1500",
                f"{region};Число заявок;штук;20;20",
            ]
        )
    dataset = upload(member_client, "отрасли.csv", "\n".join(lines).encode())
    describe(member_client, dataset)
    assert build(member_client, dataset, kind="flow", per=()).status_code == 302
    version = version_of(dataset)
    keys = {item.title: key_of(dataset, item) for item in version.series.filter(derived="")}
    url = reverse("userdata:dataset-calc", args=[dataset.public_id])
    for operation, expected in (("structure", 25), ("hhi", 6250)):
        form = {
            "op": operation,
            "table": dataset.code,
            "a": keys["Промышленность"],
            "b": keys["Отгружено всего"],
            "parts": [keys["Промышленность"], keys["Торговля"]],
        }
        preview = member_client.post(url, form)
        checked = preview.context["checked"]
        assert checked.outcome.rows[0][2] == expected
        assert not any("больше итога" in str(note) for note in checked.notes)
        saved = member_client.post(url, {**form, "action": "save"})
        assert saved.status_code == 302
        assert _exported(member_client, dataset)[checked.definition.title, 2023] == expected

        incompatible = {**form, "b": keys["Число заявок"], "action": "save"}
        rejected = member_client.post(url, incompatible)
        assert rejected.status_code == 200
        assert "приведите их к одной" in rejected.text


@pytest.mark.parametrize("with_break", [False, True])
def test_structural_shift_units_and_breaks(
    member_client: Client, warehouse: Any, with_break: bool
) -> None:
    from apps.userdata.build import build as rebuild

    lines = ["Регион;Показатель;Единица;2022;2023"]
    for region in REGIONS:
        lines.extend(
            [
                f"{region};Итог;млн руб.;2;2",
                f"{region};Промышленность;тыс. руб.;500;1000",
                f"{region};Торговля;тыс. руб.;1500;1000",
            ]
        )
    dataset = upload(member_client, "структура.csv", "\n".join(lines).encode())
    describe(member_client, dataset)
    breaks = {f"breaks-{i}": "2023" for i in (1, 2, 3)} if with_break else {}
    assert build(member_client, dataset, kind="flow", per=(), extra=breaks).status_code == 302
    keys = {r.title: key_of(dataset, r) for r in version_of(dataset).series.filter(derived="")}
    path = reverse("userdata:dataset-calc", args=[dataset.public_id])
    form = {
        "op": "structuralshift",
        "table": dataset.code,
        "b": keys["Итог"],
        "parts": [keys["Промышленность"], keys["Торговля"]],
        "first": "2022",
        "last": "2023",
    }
    preview = member_client.post(path, form)
    if with_break:
        assert "2023" in preview.context["error"]
        assert not version_of(dataset).recipe.get("formulas")
        return
    checked = preview.context["checked"]
    assert checked.definition.unit == "п. п."
    assert all(value == 25 for _, _, value in checked.outcome.rows)
    assert member_client.post(path, {**form, "action": "save"}).status_code == 302
    assert _exported(member_client, dataset)[checked.definition.title, 2023] == 25

    # Рецепт, сохранённый до приведения разрядов частей к разряду итога.
    version = version_of(dataset)
    formula = version.recipe["formulas"][-1]
    formula["expression"] = checked.definition.expression.replace(" / 1000", "")
    assert formula["expression"] != checked.definition.expression
    version.save(update_fields=["recipe"])
    rebuild(version)
    assert _exported(member_client, dataset)[checked.definition.title, 2023] == 25
    assert version_of(dataset).recipe["formulas"][-1]["expression"] == checked.definition.expression


def test_reference_and_growth_from_file_to_export(member_client: Client, warehouse: Any) -> None:
    lines = ["Регион;Показатель;Единица;2020;2021;2022"]
    for region, part, total in [
        ("Российская Федерация", ";;100", "300;;400"),
        ("Москва", "20;20;20", "100;100;121"),
        ("Тверская область", ";10;10", "900;100;100"),
        ("Курская область", ";;", "100;800;800"),
    ]:
        lines.extend([f"{region};Отрасль;руб.;{part}", f"{region};Итог;руб.;{total}"])
    dataset = upload(member_client, "доли.csv", "\n".join(lines).encode())
    describe(member_client, dataset)
    assert build(member_client, dataset, kind="flow", per=()).status_code == 302
    keys = {r.title: key_of(dataset, r) for r in version_of(dataset).series.filter(derived="")}
    url = reverse("userdata:dataset-calc", args=[dataset.public_id])
    for form, expected in [
        (
            {"op": "lq", "a": keys["Отрасль"], "b": keys["Итог"]},
            {2021: 4 / 3, 2022: (20 / 121) / (100 / 400)},
        ),
        ({"op": "annualrate", "a": keys["Итог"], "first": "2020", "last": "2022"}, {2022: 10}),
    ]:
        form["table"] = dataset.code
        response = member_client.post(url, form)
        checked = response.context["checked"]
        actual = {y: v for c, y, v in checked.outcome.rows if c == "RU-MOW"}
        assert actual == pytest.approx(expected)
        if form["op"] == "lq":
            assert "2021 — сумма по регионам с парой значений (2)" in response.text
            assert "2022 — строка России" in response.text
        saved = member_client.post(url, {**form, "action": "save"})
        assert saved.status_code == 302
        if form["op"] == "lq":
            detail = member_client.get(saved.url)
            assert "2021 — сумма по регионам с парой значений (2)" in detail.text
            assert "2022 — строка России" in detail.text
            study = Study.objects.create(owner=dataset.owner, title="Проверка базы сравнения")
            record = version_of(dataset).series.get(title=checked.definition.title)
            assert version_of(dataset).report["build"]["reference_breaks"][record.code] == [2022]
            member_client.post(
                reverse("userdata:study-edit", args=[study.public_id]),
                {"action": "add", "do": "view:map", "series": key_of(dataset, record)},
            )
            report = member_client.get(
                reverse("userdata:study-report", args=[study.public_id]), {"format": "docx"}
            )
            with zipfile.ZipFile(io.BytesIO(report.content)) as archive:
                xml = archive.read("word/document.xml").decode()
            assert "2021 — сумма по регионам с парой значений (2)" in xml
            assert "2022 — строка России" in xml
        exported = {
            y: v
            for (title, y), v in _exported(member_client, dataset).items()
            if title == checked.definition.title and v is not None
        }
        assert exported == pytest.approx(expected)
