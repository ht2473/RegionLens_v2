"""Знаменатель группового уровня: выбор ряда в браузере и восстановление карточки."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

import pytest
from django.test import Client
from django.urls import reverse
from playwright.sync_api import Page, expect

from apps.userdata import studies
from apps.userdata.models import RegionGroup, Study
from tests.e2e.conftest import open_session
from tests.e2e.test_userdata_journey import own_data  # noqa: F401
from tests.support.userdata import build, describe, key_of, upload, version_of

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def test_pooled_rate(page: Page, browser_name: str, own_data: Any, registered_user: Any) -> None:  # noqa: F811
    page.set_viewport_size({"width": 390 if browser_name == "webkit" else 1440, "height": 900})
    client = Client()
    client.force_login(registered_user)
    lines = ["Регион;Показатель;Единица;2022;2023"]
    for region, rate, weight in [
        ("Москва", 10, 800),
        ("Тверская область", 20, 200),
        ("Курская область", 8, 400),
        ("Белгородская область", 8, 600),
    ]:
        lines.extend(
            [
                f"{region};Уровень безработицы;%;{rate};{rate}",
                f"{region};Рабочая сила;человек;0;{weight}",
            ]
        )
    dataset = upload(client, "труд.csv", "\n".join(lines).encode())
    describe(client, dataset)
    assert build(client, dataset, per=()).status_code == 302
    records = {r.title: key_of(dataset, r) for r in version_of(dataset).series.filter(derived="")}
    study = Study.objects.create(owner=registered_user, title="Проверка уровня")
    RegionGroup.objects.create(
        owner=registered_user, title="Два региона", codes=["RU-MOW", "RU-TVE"]
    )
    open_session(page.context, own_data, registered_user)
    query = urlencode({"series": records["Уровень безработицы"]})
    page.goto(own_data.url + reverse("userdata:study-group", args=[study.public_id]) + "?" + query)
    page.get_by_label("Вес региона при расчёте среднего").select_option(records["Рабочая сила"])
    page.get_by_role("button", name="Поставить на поле").click()
    card = page.locator(".study-card__body").filter(has_text="Вес региона —")
    expect(card).to_contain_text("группа: 12")
    expect(card).to_contain_text("остальные регионы: 8")
    page.reload()
    expect(card).to_contain_text("Рабочая сила")
    card.get_by_text("По годам таблицей").click()
    expect(card.get_by_role("row").filter(has_text="2022")).to_contain_text("—")
    response = client.post(
        reverse("userdata:study-edit", args=[study.public_id]),
        {
            "action": "add",
            "do": "answer:group",
            "series": records["Рабочая сила"],
            "group": str(RegionGroup.objects.get(owner=registered_user).public_id),
        },
    )
    assert response.status_code == 302
    study.refresh_from_db()
    total_block = studies.blocks_of(study)[-1]
    url = reverse("userdata:study-card", args=[study.public_id, total_block["id"]])
    text = client.get(url, {"year": "2022"}).text
    assert "Доля не определена" in text
