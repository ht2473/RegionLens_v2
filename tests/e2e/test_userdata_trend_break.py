"""Проверка отметки смены методики на сохранённой карточке динамики."""

from __future__ import annotations

from typing import Any

import pytest
from django.test import Client
from django.urls import reverse
from playwright.sync_api import Page, expect

from apps.userdata import studies
from apps.userdata.models import Study
from tests.e2e.conftest import open_session
from tests.e2e.test_userdata_journey import own_data  # noqa: F401
from tests.support.userdata import build, describe, key_of, upload, version_of

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def test_change_with_break(page: Page, own_data: Any, registered_user: Any) -> None:  # noqa: F811
    client = Client()
    client.force_login(registered_user)
    lines = ["Регион;Показатель;Единица;2020;2025"]
    for region in ("Российская Федерация", "Москва", "Тверская область", "Курская область"):
        lines.append(f"{region};Объём поставок;тонн;10;20")
    dataset = upload(client, "поставки.csv", "\n".join(lines).encode())
    describe(client, dataset)
    assert build(client, dataset, per=(), extra={"breaks-1": "2021"}).status_code == 302
    record = version_of(dataset).series.get(derived="")
    key = key_of(dataset, record)
    url = reverse("userdata:dataset-calc", args=[dataset.public_id])
    response = client.post(
        url,
        {
            "op": "annualrate",
            "table": dataset.code,
            "a": key,
            "first": "2020",
            "last": "2025",
            "action": "save",
        },
    )
    assert "Период пересекает смену методики в 2021 году" in response.text
    study = Study.objects.create(owner=registered_user, title="Проверка динамики", year=2025)
    assert (
        client.post(
            reverse("userdata:study-edit", args=[study.public_id]),
            {"action": "add", "do": "answer:change", "series": key},
        ).status_code
        == 302
    )
    study.refresh_from_db()
    block = studies.blocks_of(study)[-1]
    open_session(page.context, own_data, registered_user)
    page.goto(own_data.url + reverse("userdata:study-card", args=[study.public_id, block["id"]]))
    expect(page.locator("body")).to_contain_text("Смена методики")
    expect(page.locator("body")).not_to_contain_text("+100")
    assert "L" not in (page.locator(".sparkline__line").get_attribute("d") or "")


def test_localisation_basis_on_saved_page(page: Page, own_data: Any, registered_user: Any) -> None:  # noqa: F811
    client = Client()
    client.force_login(registered_user)
    lines = ["Регион;Показатель;Единица;2021;2022"]
    for region, part, total in [
        ("Российская Федерация", ";100", ";400"),
        ("Москва", "20;20", "100;100"),
        ("Тверская область", "10;10", "100;100"),
        ("Курская область", ";", "800;800"),
    ]:
        lines.extend([f"{region};Отрасль;руб.;{part}", f"{region};Итог;руб.;{total}"])
    dataset = upload(client, "отрасль.csv", "\n".join(lines).encode())
    describe(client, dataset)
    assert build(client, dataset, kind="flow", per=()).status_code == 302
    keys = {r.title: key_of(dataset, r) for r in version_of(dataset).series.filter(derived="")}
    saved = client.post(
        reverse("userdata:dataset-calc", args=[dataset.public_id]),
        {
            "action": "save",
            "op": "lq",
            "table": dataset.code,
            "a": keys["Отрасль"],
            "b": keys["Итог"],
        },
    )
    assert saved.status_code == 302
    open_session(page.context, own_data, registered_user)
    page.goto(own_data.url + saved.url)
    method = page.locator(".own-formula__method")
    expect(method).to_contain_text("2021 — сумма по регионам с парой значений (2)")
    expect(method).to_contain_text("2022 — строка России")
