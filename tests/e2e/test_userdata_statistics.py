"""Пограничные статистические расчёты на карточках и в выгрузке."""

from __future__ import annotations

import io
import zipfile
from typing import Any

import pytest
from django.test import Client
from django.urls import reverse
from openpyxl import load_workbook
from playwright.sync_api import Page, expect

from apps.catalog.models import Territory
from apps.userdata import related, studies
from apps.userdata.models import Study
from tests.e2e.conftest import open_session
from tests.e2e.test_userdata_journey import own_data  # noqa: F401
from tests.support.userdata import build, describe, key_of, upload, version_of

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def test_statistical_cards(
    page: Page,
    own_data: Any,  # noqa: F811
    registered_user: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = Client()
    client.force_login(registered_user)
    regions = list(Territory.objects.comparable().order_by("code")[:30])
    levels = {r.code: i + 1 for i, r in enumerate(regions)}
    lines = [
        "Регион;Показатель;Единица;2021;2022",
        *[f"{r.name_ru};Доля поставок;%;{levels[r.code]};{levels[r.code]}" for r in regions],
    ]
    isolated = [
        "RU-KGD",
        "RU-AD",
        "RU-CR",
        "RU-MOW",
        "RU-MUR",
        "RU-PRI",
        "RU-SAK",
        "RU-SPE",
        "RU-YEV",
        "RU-AST",
        "RU-BEL",
        "RU-ROS",
        "RU-DA",
        "RU-IN",
        "RU-KB",
        "RU-CHU",
        "RU-ZAB",
        "RU-ALT",
        "RU-KK",
        "RU-OMS",
    ]
    for i, region in enumerate(Territory.objects.filter(code__in=isolated), start=1):
        lines.append(f"{region.name_ru};Доля заявок;%;{i};{i}")
    dataset = upload(client, "доли.csv", "\n".join(lines).encode())
    describe(client, dataset)
    assert build(client, dataset, kind="relative", per=()).status_code == 302
    keys = {r.title: key_of(dataset, r) for r in version_of(dataset).series.filter(derived="")}
    # Контрольный показатель сайта имеет те же ранги.
    monkeypatch.setattr(
        related,
        "region_matrix",
        lambda keys, year: {k: {"values": levels, "year": year} for k in keys},
    )
    study = Study.objects.create(owner=registered_user, title="Статистические контроли", year=2022)
    open_session(page.context, own_data, registered_user)
    for question, key in (("related", keys["Доля поставок"]), ("neighbours", keys["Доля заявок"])):
        assert (
            client.post(
                reverse("userdata:study-edit", args=[study.public_id]),
                {"action": "add", "do": f"answer:{question}", "series": key},
            ).status_code
            == 302
        )
        study.refresh_from_db()
        block = studies.blocks_of(study)[-1]
        page.goto(
            own_data.url + reverse("userdata:study-card", args=[study.public_id, block["id"]])
        )
        expect(page.locator("body")).to_contain_text(
            "q" if question == "related" else "нет ни одной соседней пары"
        )
        if question == "related":
            expect(page.locator("body")).to_contain_text("0,001")
    report = reverse("userdata:study-report", args=[study.public_id])
    with zipfile.ZipFile(io.BytesIO(client.get(report, {"format": "docx"}).content)) as archive:
        word = archive.read("word/document.xml").decode()
    workbook = load_workbook(
        io.BytesIO(client.get(report, {"format": "xlsx"}).content), read_only=True
    )
    for marker in ("нет ни одной соседней пары", "0,001"):
        assert marker in word
        assert any(marker in str(sheet["A1"].value) for sheet in workbook)


def test_six_industries_on_saved_page(page: Page, own_data: Any, registered_user: Any) -> None:  # noqa: F811
    client = Client()
    client.force_login(registered_user)
    lines = ["Регион;Показатель;Единица;2020;2021"]
    for i in range(6):
        for region, start, end in [
            ("Москва", 0 if i == 0 else 10, 5 if i == 0 else 10),
            ("Российская Федерация", 100, 120 if i == 0 else 100),
            ("Курская область", 10, 10),
            ("Тверская область", 10, 10),
            ("Белгородская область", 10, 10),
        ]:
            lines.append(f"{region};Отрасль {i + 1};тонн;{start};{end}")
    dataset = upload(client, "отрасли.csv", "\n".join(lines).encode())
    describe(client, dataset)
    assert build(client, dataset, kind="flow", per=()).status_code == 302
    parts = [
        key_of(dataset, r) for r in version_of(dataset).series.filter(derived="").order_by("title")
    ]
    assert len(parts) == 6, (
        version_of(dataset).error,
        version_of(dataset).state,
        version_of(dataset).report.get("extract", {}).keys(),
    )
    url = reverse("userdata:dataset-calc", args=[dataset.public_id])
    form = {
        "op": "shiftshare",
        "a": parts[0],
        "table": dataset.code,
        "parts": parts,
        "first": "2020",
        "last": "2021",
    }
    preview = client.post(url, form)
    values = preview.context["checked"].outcome.rows
    assert next(v for c, y, v in values if c == "RU-MOW" and y == 2021) == pytest.approx(5 / 3)
    saved = client.post(url, {**form, "action": "save"})
    assert saved.status_code == 302
    open_session(page.context, own_data, registered_user)
    page.goto(own_data.url + saved.url)
    expect(page.locator(".own-formula__method")).to_contain_text("2021 — строка России")
    book = load_workbook(
        io.BytesIO(
            client.get(reverse("userdata:download", args=[dataset.public_id, "xlsx"])).content
        ),
        read_only=True,
    )
    effects = {
        r[6].split(": ")[-1]: r[-3]
        for r in book.active.values
        if r[1] == "RU-MOW" and r[4] == 2021 and r[6].startswith("Сдвиг-доля")
    }
    assert effects == pytest.approx(
        {"рост базы сравнения": 5 / 3, "отраслевая структура": -5 / 3, "региональный сдвиг": 5}
    )
