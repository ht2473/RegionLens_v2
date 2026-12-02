"""
Представление своих данных в браузере: «В исследование» с холста, исследование с карточками,
закрытая ссылка и её читатель на телефоне, картинки карты и графиков; разметка — под
аудитом доступности, переполнения нет.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.template.loader import render_to_string
from playwright.sync_api import Browser, BrowserContext, Page, expect

from apps.core.charts import waterfall_option
from tests.e2e.conftest import open_session
from tests.e2e.test_accessibility import AUDIT_SCRIPT
from tests.e2e.test_cabinet_journeys import sign_in
from tests.e2e.test_responsive import OVERFLOW_SCRIPT
from tests.e2e.test_userdata_journey import _walk

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


@pytest.fixture
def own_data(settings: Any, tmp_path: Path, warehouse_committed: Path, site: Any) -> Iterator[Any]:
    """Каталог таблиц на время сценария; сервер — с собранным складом."""
    settings.USERDATA_DIR = tmp_path / "userdata"
    cache.clear()
    yield site
    shutil.rmtree(settings.USERDATA_DIR, ignore_errors=True)


def _audit(page: Page, problems: list[str]) -> None:
    page.wait_for_load_state("networkidle")
    problems.extend(f"{page.url}: {item}" for item in page.evaluate(AUDIT_SCRIPT))
    overflow = page.evaluate(OVERFLOW_SCRIPT)
    if overflow["overflow"] > 0:
        problems.append(f"{page.url}: переполнение {overflow}")


def _study_with_link(page: Page, base: str) -> str:
    """
    Таблица → исследование с первыми карточками → карта на холсте → «В исследование» (то же)
    ещё одной картой из меню «Сохранить» → «Открыть» в сообщении → заметка → закрытая
    ссылка; вернуть ссылку.
    """
    _walk(page, base)
    page.locator(".study-card__open").first.click()
    page.wait_for_url("**/map/**")
    page.locator("button[popovertarget=save-menu]").click()
    page.locator("#save-menu button[name=study]").first.click()
    page.locator(".toast a").click()
    page.wait_for_url("**/own-data/studies/**")
    # Пять первых карточек (одна из них — карта) и добавленная карта.
    expect(page.locator(".study-card__body")).to_have_count(6)
    expect(page.locator(".study-card__body .geo-map, .study-card__body .tile-map")).to_have_count(2)
    page.locator(".study-add-note > summary").click()
    page.fill("#study-new-note", "Вывод к карте")
    page.locator(".study-add-note__form button[type=submit]").click()
    expect(page.locator(".study-note__body")).to_contain_text("Вывод к карте")
    return share_link(page)


def share_link(page: Page) -> str:
    """Создать закрытую ссылку в окне «Поделиться»; вернуть её адрес."""
    page.locator("button[popovertarget=study-share]").click()
    page.locator("#own-shares form.own-share-form button[type=submit]").click()
    page.wait_for_load_state("networkidle")
    # Новая ссылка показывается сразу: окно «Поделиться» открыто.
    expect(page.locator("#own-share-url")).to_be_visible()
    return page.locator("#own-share-url").input_value()


def test_study_and_link_desktop(
    page: Page, own_data: Any, registered_user: Any, browser: Browser
) -> None:
    page.set_viewport_size({"width": 1440, "height": 900})
    sign_in(page, own_data, registered_user.email)
    problems: list[str] = []
    link = _study_with_link(page, own_data.url)
    _audit(page, problems)
    # Картинка карты с подписью — файлами PNG и SVG.
    card = page.locator(".study-card__body:has([data-map-download])").first
    card.locator("[data-map-download] summary").click()
    for kind in ("png", "svg"):
        with page.expect_download() as download:
            card.locator(".chart-save", has_text=kind.upper()).first.click()
        assert download.value.suggested_filename.endswith(f".{kind}")
    reader = browser.new_context(viewport={"width": 1440, "height": 900}, locale="ru-RU")
    try:
        other = reader.new_page()
        other.goto(link)
        expect(other.locator(".page-head .kicker")).to_contain_text("открыто по закрытой ссылке")
        expect(other.locator(".study-card__body")).to_have_count(6)
        assert other.locator("form[action$='/edit/']").count() == 0
        _audit(other, problems)
    finally:
        reader.close()
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize(
    ("language", "privacy"),
    [("ru", "открыто по закрытой ссылке"), ("en", "opened by a private link")],
)
def test_study_link_phone(
    page: Page,
    own_data: Any,
    registered_user: Any,
    phone_context: BrowserContext,
    *,
    language: str,
    privacy: str,
) -> None:
    page.set_viewport_size({"width": 1440, "height": 900})
    sign_in(page, own_data, registered_user.email)
    link = _study_with_link(page, own_data.url)
    phone_context.set_extra_http_headers({"Accept-Language": language})
    phone = phone_context.new_page()
    problems: list[str] = []
    phone.goto(link)
    expect(phone.locator("html")).to_have_attribute("lang", language)
    expect(phone.locator(".study-card__body")).to_have_count(6)
    _audit(phone, problems)
    width = phone.locator(".study-card").first.evaluate("e => e.getBoundingClientRect().width")
    assert width > 340
    phone.locator(".study-card__open").first.click()
    phone.wait_for_url("**/map/**")
    expect(phone.locator(".surface-head__private")).to_have_text(privacy)
    _audit(phone, problems)
    assert not problems, "\n".join(problems)


def test_chart_image_on_canvas(page: Page, own_data: Any, registered_user: Any) -> None:
    open_session(page.context, own_data, registered_user)
    page.set_viewport_size({"width": 1440, "height": 900})
    _walk(page, own_data.url)
    page.locator(".study-card__open").first.click()
    page.wait_for_url("**/map/**")
    page.goto(page.url.replace("/map/", "/compare/"))
    page.wait_for_load_state("networkidle")
    chart = page.locator("rl-chart").first
    chart.scroll_into_view_if_needed()
    chart.hover()
    group = page.locator(".chart-save-group").first
    expect(group).to_be_visible()
    for kind in ("png", "svg"):
        with page.expect_download() as download:
            group.locator(".chart-save", has_text=kind.upper()).click()
        name = download.value.suggested_filename
        assert name.startswith("RegionLens — ")
        assert name.endswith(f".{kind}")
        if kind == "svg":
            text = Path(download.value.path()).read_text(encoding="utf-8")
            assert "загружены пользователем" in text


def test_waterfall_leaves_room_for_bars_and_signed_values(
    phone_context: BrowserContext, site: Any, warehouse_committed: Path
) -> None:
    """Длинные названия в карточке не вытесняют столбцы, знак виден в таблице и на чертеже."""
    long_name = "Средние предприятия, весь экспорт — стоимость в тысячах долларов США"
    steps = [
        {"name": "2020", "start": 0, "end": 42_309_475, "total": True, "label": "42 309 475"},
        {
            "name": long_name,
            "start": 42_309_475,
            "end": 37_315_892,
            "total": False,
            "label": "−4 993 583",
        },
        {"name": "2021", "start": 0, "end": 37_315_892, "total": True, "label": "37 315 892"},
    ]
    markup = render_to_string(
        "userdata/cards/_contributions.html",
        {
            "card": {
                "prefix": "test-waterfall",
                "title": "Экспорт",
                "by_parts": True,
                "change": "−4 993 583",
                "since": 2020,
                "year": 2021,
                "first": steps[0]["label"],
                "last": steps[-1]["label"],
                "count": 85,
                "steps": steps,
                "chart": waterfall_option(steps),
                "chart_height": 240,
            }
        },
    )
    page = phone_context.new_page()
    page.goto(f"{site.url}/ru/compare/")
    page.evaluate(
        """markup => {
            const fixture = document.createElement('section');
            fixture.className = 'chart-frame';
            fixture.innerHTML = markup;
            document.querySelector('main').prepend(fixture);
        }""",
        markup,
    )
    chart = page.locator('[data-chart-layout="waterfall"]')
    chart.scroll_into_view_if_needed()
    expect(chart.locator("canvas").first).to_be_visible()
    plot = chart.evaluate(
        """node => {
            const model = node.instance.getModel();
            const rect = model.getComponent('grid').coordinateSystem.getRect();
            const bars = model.getSeriesByIndex(1).getData();
            return { share: rect.width / node.clientWidth, width: bars.getItemLayout(1).width };
        }"""
    )
    assert plot["share"] > 0.27 and plot["width"] > 5
    chart.evaluate(
        "node => node.instance.dispatchAction({type:'showTip', seriesIndex:1, dataIndex:1})"
    )
    readout = chart.locator(".chart-tooltip__readout")
    expect(readout).to_contain_text(long_name)
    expect(readout).to_contain_text("−4 993 583")
    chart.evaluate("node => node.instance.dispatchAction({type:'hideTip'})")
    fixture = chart.locator("..")
    with page.expect_download() as downloaded:
        fixture.locator(".chart-save", has_text="SVG").tap()
    assert "−4 993 583" in Path(downloaded.value.path()).read_text(encoding="utf-8")
    fixture.locator("summary").tap()
    expect(fixture.get_by_role("row", name=f"{long_name} −4 993 583")).to_be_visible()
