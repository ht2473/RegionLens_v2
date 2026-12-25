"""Браузерные проверки маршрутов, линзы и сравнения на главной."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import Page, expect

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def test_itinerary_survives_reload(page: Page, site: Any, warehouse_committed: Any) -> None:
    """Маршрут и выбранная остановка переживают смену карты и открытие ссылки."""
    page.goto(f"{site.url}/ru/")
    page.wait_for_selector("rl-journey:defined")
    page.locator(".journey__count select").select_option("volga")
    page.locator(".journey [data-step='1']").click()
    choice = page.locator(".journey__pick select")
    place = choice.input_value()
    assert parse_qs(urlsplit(page.url).query)["place"] == [place]
    page.locator("#home-map-series").select_option(index=1)
    expect(page.locator("#home-map-year")).to_be_visible()
    page.reload()
    expect(choice).to_have_value(place)
    expect(page.locator(".journey__count select")).to_have_value("volga")
    assert page.locator(".journey__scene").evaluate("img => img.naturalWidth > 0")


def test_lens_and_comparison(page: Page, site: Any, warehouse_committed: Any) -> None:
    """Линза и перестановка сравниваемых регионов не сбрасывают друг друга."""
    page.goto(f"{site.url}/ru/")
    page.locator(".lens-button").click()
    handle = page.locator(".time-lens__handle")
    expect(handle).to_be_visible()
    expect(page.locator("[data-scale-pair]")).to_be_visible()
    page.locator("#lens-year").select_option(index=0)
    expect(handle).to_be_visible()
    year = page.locator("#lens-year").input_value()
    left = page.locator("#pair-left").input_value()
    page.locator("#pair-swap").click()
    expect(page.locator("#pair-right")).to_have_value(left)
    page.reload()
    expect(handle).to_be_visible()
    expect(page.locator("#lens-year")).to_have_value(year)
    expect(page.locator("#pair-right")).to_have_value(left)
    page.locator("[data-lens-toggle]").click()
    expect(page.locator("[data-scale-year]")).to_be_visible()
    expect(handle).to_have_count(0)


def test_lens_pins_both_values(page: Page, site: Any, warehouse_committed: Any) -> None:
    """Выбранный регион и два года сохраняются в адресе. У линзы один разделитель."""
    page.goto(f"{site.url}/ru/?series=Y477110378%3A00&lens=1&split=52#atlas")
    expect(page.locator(".time-lens__handle")).to_be_visible()
    expect(page.locator("#live-map .live-map__time")).to_be_hidden()
    page.locator("#lens-year").select_option(index=0)
    expect(page.locator(".time-lens__handle")).to_be_visible()
    page.locator("#lens-right").select_option(index=1)
    page.locator("#live-map [data-live='region-select']").select_option("RU-TA")
    expected = page.locator("#live-map").evaluate(
        """m => [m.lens.select.value, m.year].map(
            y => m.frames[y].values[m.index.get('RU-TA')] || '—')"""
    )
    expect(page.locator("[data-lens-values] strong")).to_have_text(expected)
    page.reload()
    expect(page.locator(".time-lens__handle")).to_have_attribute("aria-valuenow", "52")
    expect(page.locator("[data-lens-values] strong")).to_have_text(expected)
    page.locator("#live-map [data-region='RU-MOW']").first.focus()
    expect(page.locator("[data-lens-name]")).to_contain_text("Татарстан")
    page.locator("[data-lens-reset]").click()
    expect(page.locator("[data-lens-name]")).to_have_text("Россия")
    assert "lensRegion" not in parse_qs(urlsplit(page.url).query)


def test_find_panorama_by_capital(page: Page, site: Any, warehouse_committed: Any) -> None:
    """Регион находится по центру, даже если на рисунке другая точка маршрута."""
    page.goto(f"{site.url}/ru/")
    picker = page.locator("rl-journey:defined .journey__pick select")
    picker.press("Enter")
    dialog = page.locator(".place-dialog")
    field = dialog.locator("input")
    field.fill("Иркутск")
    expect(dialog.locator("#place-list button:visible")).to_have_count(1)
    field.press("Enter")
    expect(picker).to_have_value("RU-IRK")
    expect(page.locator(".journey__pin")).to_contain_text("Байкал")
    picker.press("Enter")
    field.fill("абвгдеёж")
    expect(dialog.get_by_role("status")).to_be_visible()
    field.press("Escape")
    expect(picker).to_be_focused()
    expect(picker).to_have_value("RU-IRK")


@pytest.mark.parametrize("language", ["ru", "en"])
def test_ranked_stops_use_territory_names(
    page: Page, site: Any, warehouse_committed: Any, language: str
) -> None:
    """Числа относятся к субъектам, даже когда иллюстрация подписана названием памятника."""
    page.goto(f"{site.url}/{language}/")
    page.wait_for_selector("rl-journey:defined")
    page.locator(".journey__count select").select_option("Y477110378:00")
    expect(page.locator(".journey__count select")).to_be_enabled()
    place = page.locator(".journey__pick select")
    place.select_option("RU-MOW")
    expect(page.locator(".journey__stop[aria-current=true] strong")).to_have_text(
        "Москва" if language == "ru" else "Moscow"
    )
    place.select_option("RU-IRK")
    expect(page.locator(".journey__stop[aria-current=true] strong")).to_have_text(
        place.locator("option:checked").inner_text()
    )
    page.locator(".journey__count select").select_option("journey")
    place.select_option("RU-KHM")
    expect(page.locator(".journey__pin")).to_contain_text(
        "Археопарк" if language == "ru" else "Archeopark"
    )


def test_direct_route_is_ready_before_scripts(
    page: Page, site: Any, warehouse_committed: Any
) -> None:
    """Прямая ссылка сразу показывает правильную иллюстрацию, соседей и номер в маршруте."""
    page.route("**/*.js*", lambda route: route.abort())
    page.goto(f"{site.url}/ru/?route=volga&place=RU-NIZ")
    expect(page.locator(".journey__scene")).to_have_attribute(
        "src", re.compile(r"/atlas/niz\.svg$")
    )
    expect(page.locator(".journey__count b")).to_have_text("04")
    expect(page.locator("[data-total]")).to_have_text("11")
    expect(page.locator(".journey__intro > p").first).to_contain_text("85")
    active = page.locator(".journey__stop[aria-current=true]")
    expect(active).to_contain_text("Нижний Новгород")
    assert active.get_attribute("href") == page.locator(".journey__pin").get_attribute("href")
    page.goto(f"{site.url}/en/?route=Y477110378%3A00&place=RU-MOW")
    expect(active.locator("strong")).to_have_text("Moscow")
    expect(active.locator("small")).to_contain_text("№")
    expect(page.locator(".journey__pin span")).to_have_text(active.locator("small").inner_text())


def test_failed_ranking_keeps_previous_itinerary(
    page: Page, site: Any, warehouse_committed: Any
) -> None:
    """При отказе загрузки остаёмся на остановке и можем выбрать маршрут повторно."""
    page.set_viewport_size({"width": 320, "height": 780})
    page.goto(f"{site.url}/ru/?place=RU-SAM&route=volga")
    picker = page.locator("rl-journey:defined .journey__count select")
    page.route("**/showcase/route/?*", lambda route: route.fulfill(status=503), times=1)
    metric = "Y477110378:00"
    picker.select_option(metric)
    expect(page.locator("[data-route-error]")).to_be_visible()
    expect(picker).to_have_value("volga")
    expect(page.locator(".journey__pick select")).to_have_value("RU-SAM")
    assert parse_qs(urlsplit(page.url).query)["route"] == ["volga"]
    picker.select_option(metric)
    expect(picker).to_be_enabled()
    expect(page.locator("[data-route-error]")).to_be_hidden()
    expect(page.locator(".journey__pin span")).to_contain_text("№")


@pytest.mark.parametrize(
    ("lang", "query", "code"),
    [("ru", "Ростов  на Дону", "RU-ROS"), ("en", "Khanty Mansiysk", "RU-KHM")],
)
@pytest.mark.usefixtures("warehouse_committed")
def test_place_search_ignores_punctuation(
    page: Page, site: Any, lang: str, query: str, code: str
) -> None:
    """Пробелы и дефисы в названиях не мешают выбору региона на телефоне."""
    page.set_viewport_size({"width": 320, "height": 780})
    page.goto(f"{site.url}/{lang}/?place=RU-NIZ&route=volga")
    picker = page.locator("rl-journey:defined .journey__pick select")
    picker.press("Enter")
    field = page.locator(".place-dialog input")
    field.press("Enter")
    expect(picker).to_have_value("RU-NIZ")
    field.fill(query)
    expect(page.locator("#place-list button:visible")).to_have_count(1)
    field.press("Enter")
    expect(picker).to_have_value(code)
    expect(page.locator(".journey__count select")).to_have_value("journey")
    assert picker.locator("option:checked").inner_text() in (
        page.locator(".journey__pin").get_attribute("aria-label") or ""
    )


def test_inline_reports_keep_context(page: Page, site: Any, warehouse_committed: Any) -> None:
    """Режимы не отправляют читателя на другой экран и сохраняют год и маршрут."""
    page.goto(f"{site.url}/ru/?route=volga&place=RU-TA#atlas")
    page.locator("#atlas-ranking").click()
    expect(page.locator("#atlas-ranking")).to_have_attribute("aria-current", "true")
    expect(page.locator("#home-map-series")).to_have_value("Y477110378:00")
    year = page.locator("#home-map-year").select_option(index=0)[0]
    expect(page).to_have_url(re.compile(f"year={year}"))
    page.locator("#atlas-table").click()
    expect(page.locator("#atlas-table")).to_have_attribute("aria-current", "true")
    page.locator(".atlas-context input").fill("татар")
    expect(page.locator("#atlas-rows tr:visible")).to_have_count(1)
    page.locator("#atlas-distribution").click()
    expect(page.locator(".atlas-bins")).to_be_visible()
    page.locator("#atlas-lens").click()
    handle = page.locator(".time-lens__handle")
    expect(handle).to_be_visible()
    page.locator(".time-lens input").evaluate(
        "e => { e.value = 32; e.dispatchEvent(new Event('input')) }"
    )
    expect(page).to_have_url(re.compile("split=32"))
    handle.press("Home")
    expect(handle).to_have_attribute("aria-valuenow", "0")
    handle.press("Shift+ArrowRight")
    expect(handle).to_have_attribute("aria-valuenow", "10")
    page.locator("#atlas-map").click()
    expect(handle).to_have_count(0)
    expect(page.locator("#atlas-map")).to_have_attribute("aria-current", "true")
    assert urlsplit(page.url).path == "/ru/"
    params = parse_qs(urlsplit(page.url).query)
    assert params["year"] == [year] and params["place"] == ["RU-TA"]
    assert params["route"] == ["volga"] and "lens" not in params
    page.go_back()
    expect(handle).to_have_attribute("aria-valuenow", "10")
    expect(page.locator("#home-map-year")).to_have_value(year)


def test_lens_failure_returns_to_map(page: Page, site: Any, warehouse_committed: Any) -> None:
    """Сбой общей шкалы не оставляет ложный режим сравнения."""
    page.goto(f"{site.url}/ru/?series=Y477110378:00")
    page.route("**/*basis=*", lambda route: route.abort())
    page.locator("#atlas-lens").click()
    expect(page.locator("[data-lens-error]")).to_be_visible()
    expect(page.locator("#atlas-map")).to_have_attribute("aria-current", "true")
    expect(page.locator("#atlas-lens")).to_have_attribute("aria-pressed", "false")
    page.unroute("**/*basis=*")
    page.locator("#atlas-lens").click()
    expect(page.locator(".time-lens__handle")).to_be_visible()
    expect(page.locator("[data-lens-error]")).to_be_hidden()


def test_region_preview_clears(page: Page, site: Any, warehouse_committed: Any) -> None:
    """После ухода с карты подпись исчезает, повторный вход снова показывает её."""
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(f"{site.url}/ru/regions/")
    preview = page.locator(".regions-preview")
    region = page.locator(".regions-map a[data-territory='RU-TA']").first
    search = page.locator(".regions input[name=q]")
    search.hover()
    original = search.bounding_box()
    for _ in range(2):
        region.dispatch_event("pointerover")
        expect(preview).to_be_visible()
        page.locator(".regions-map").dispatch_event("pointerleave")
        expect(preview).to_be_hidden()
    region.focus()
    expect(preview).to_be_visible()
    search.focus()
    expect(preview).to_be_hidden()
    assert original == search.bounding_box()


def test_passport_comparison(page: Page, site: Any, warehouse_committed: Any) -> None:
    """Шкала и список сравнения согласованы и переживают смену показателя."""
    page.goto(f"{site.url}/ru/regions/respublika-tatarstan/")
    peer = page.locator("rl-portrait:defined select")
    peer.select_option("RU-KB")
    page.locator("#portrait-2").click()
    expect(page.locator("#portrait-2")).to_have_attribute("aria-current", "true")
    page.reload()
    expect(peer).to_have_value("RU-KB")
    expect(page.locator(".portrait-bars .is-peer")).to_have_count(1)
    expect(page.locator(".portrait-bars .is-own")).to_have_count(1)
    slider = page.locator(".portrait-bars input")
    assert slider.input_value() == peer.locator("option:checked").get_attribute("data-at")
    page.set_viewport_size({"width": 320, "height": 760})
    slider.scroll_into_view_if_needed()
    for i in (0, 2, 5, 11):
        point = page.locator(".portrait-bars i").nth(i).bounding_box()
        assert point
        page.mouse.click(point["x"] + point["width"] / 2, point["y"] + point["height"] / 2)
        expect(slider).to_have_value(str(i))
    peer.select_option("")
    expect(page.locator(".portrait-bars .is-peer")).to_have_count(0)
    assert "peer" not in parse_qs(urlsplit(page.url).query)


def test_route_dialog(page: Page, site: Any, warehouse_committed: Any) -> None:
    """Из поля маршрута можно найти поездку или рейтинг, отменить и выбрать снова."""
    page.goto(f"{site.url}/ru/")
    routes = page.locator("rl-journey:defined .journey__count select")
    routes.press("Enter")
    dialog = page.locator(".place-dialog")
    field = dialog.locator("input")
    field.fill("зарплата")
    expect(dialog.locator("#place-list button:visible")).to_have_count(1)
    field.press("Escape")
    expect(routes).to_be_focused()
    routes.click()
    expect(field).to_have_value("")
    field.fill("по волге")
    field.press("ArrowDown")
    page.keyboard.press("Enter")
    expect(routes).to_have_value("volga")
    expect(dialog).to_be_hidden()
