"""Сенсорные сценарии панели, карты и таблицы, общие для Chromium и WebKit."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from django.core.management import call_command
from playwright.sync_api import BrowserContext, Page, Route, expect

from tests.e2e.conftest import open_session

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def test_search_on_touch_hides_key_hints_but_keeps_progress(
    phone_context: BrowserContext, site: Any
) -> None:
    page = phone_context.new_page()
    page.goto(f"{site.url}/ru/")
    page.locator(".app-header__burger").tap()
    page.locator('#mobile-nav [data-dialog-open="palette"]').tap()
    palette = page.locator("#palette")
    footer = palette.locator(".palette__footer")
    expect(palette).to_be_visible()
    expect(footer).to_be_hidden()
    loading = []

    def observe_search(route: Route) -> None:
        indicator = palette.locator("#palette-indicator")
        loading.append(indicator.is_visible() and not palette.locator("kbd:visible").count())
        route.continue_()

    page.route("**/search/suggest/?*", observe_search)
    palette.locator("input").fill("Татарстан")
    result = palette.locator(".palette__item--answer")
    expect(result).to_be_visible()
    expect(footer).to_be_hidden()
    assert loading == [True]

    palette.locator(".palette__close").tap()
    expect(palette).to_be_hidden()
    page.keyboard.press("Control+k")
    expect(palette).to_be_visible()
    page.keyboard.press("Escape")
    expect(palette).to_be_hidden()


def test_language_menu_stays_by_the_button(phone_context: BrowserContext, site: Any) -> None:
    page = phone_context.new_page()
    page.set_viewport_size({"width": 384, "height": 776})
    page.goto(f"{site.url}/en/about/")
    trigger = page.locator(".language-menu__trigger")
    trigger.tap()
    menu = page.locator("#language-menu-panel")
    expect(menu).to_have_attribute("data-anchored", "")
    page.wait_for_function(
        """() => {
            const menu = document.querySelector('#language-menu-panel').getBoundingClientRect();
            const trigger = document.querySelector('.language-menu__trigger');
            const button = trigger.getBoundingClientRect();
            return menu.top >= button.bottom && menu.top - button.bottom < 16
                && Math.abs(menu.right - button.right) <= 1;
        }"""
    )
    expect(menu.get_by_role("link", name="English")).to_have_attribute("aria-current", "true")
    menu.get_by_role("link", name="Русский").tap()
    page.wait_for_url("**/ru/about/")


def test_tap_above_map_indicator_does_not_open_it(
    phone_context: BrowserContext, site: Any, warehouse_committed: Any
) -> None:
    page = phone_context.new_page()
    page.set_viewport_size({"width": 384, "height": 776})
    page.goto(f"{site.url}/ru/")
    picker = page.locator("#home-map-series")
    picker.scroll_into_view_if_needed()
    picker.evaluate("e => e.addEventListener('click', () => { e.dataset.clicked = ''; })")
    box = picker.bounding_box()
    assert box is not None
    page.touchscreen.tap(box["x"] + box["width"] - 17, box["y"] - 5)
    assert picker.get_attribute("data-clicked") is None
    picker.tap()
    expect(picker).to_have_attribute("data-clicked", "")


def test_home_indicator_and_return(
    phone_context: BrowserContext, site: Any, warehouse_committed: Any
) -> None:
    page = phone_context.new_page()
    # Отправка первого выбора не зависит от догрузки счётчиков и текстовых фильтров.
    page.route("**/ui/forms*.js", lambda route: route.abort())
    page.goto(f"{site.url}/ru/")
    series = page.locator("#home-map-series")
    year = page.locator("#home-map-year")
    expect(year).to_have_count(0)
    series.select_option("Y477110378:00")
    expect(year).to_be_visible()
    expect(page).to_have_url(re.compile(r"[?&]series=Y477110378(%3A|:)00"))
    expect(series).to_have_value("Y477110378:00")
    series.select_option("")
    expect(year).to_have_count(0)
    expect(series).to_have_value("")
    page.go_back()
    expect(year).to_be_visible()
    expect(series).to_have_value("Y477110378:00")


@pytest.mark.parametrize("width", [320, 768, 1536])
def test_home_map_keeps_position(
    page: Page, site: Any, warehouse_committed: Any, width: int
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(f"{site.url}/ru/")
    page.wait_for_selector("rl-map-viewer:defined")
    page.evaluate("document.fonts.ready")
    series = page.locator("#home-map-series")
    series.focus()
    page.evaluate("window.scrollTo(0, 100)")
    page.evaluate(
        """() => {
            window.positions = [];
            function measure() {
                const controls = ["#home-map-series", ".live-map__canvas .geo-map"];
                const row = controls.flatMap(selector => {
                    const r = document.querySelector(selector).getBoundingClientRect();
                    return [r.x, r.y, r.width, r.height];
                });
                positions.push([scrollY, ...row]);
                window.measureFrame = requestAnimationFrame(measure);
            }
            measure();
        }"""
    )
    for index in (1, 2, 0):
        series.select_option(index=index)
        page.wait_for_function(
            """index => document.querySelector("#live-map").state?.series ===
                document.querySelector("#home-map-series").options[index].value""",
            arg=index,
        )
        expect(series).to_be_focused()
        page.evaluate(
            "new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
        )
    frames = page.evaluate("() => { cancelAnimationFrame(measureFrame); return positions; }")
    for frame in frames[1:]:
        assert frame == pytest.approx(frames[0], abs=1)


def test_region_picker_keeps_the_card_close_in_reach(
    phone_context: BrowserContext, site: Any, warehouse_committed: Any
) -> None:
    page = phone_context.new_page()
    page.set_viewport_size({"width": 384, "height": 540})
    page.goto(f"{site.url}/ru/")
    picker = page.get_by_label("Найти регион", exact=True)
    expect(picker).to_be_visible()
    picker.focus()
    picker.select_option("RU-MOW")
    card = page.locator("#region-card:modal")
    expect(card.get_by_role("heading", name="Москва")).to_be_visible()
    content = card.locator(".region-card__content")
    bottom = content.evaluate("e => { e.scrollTop = e.scrollHeight; return e.scrollTop; }")
    assert bottom > 0
    assert page.evaluate("getComputedStyle(document.documentElement).overflowY") == "hidden"
    close = card.get_by_role("button", name="Закрыть", exact=True)
    expect(close).to_be_in_viewport()
    close.tap()
    expect(card).to_have_count(0)
    expect(picker).to_be_focused()


def test_home_district_preview(page: Page, site: Any, warehouse_committed: Any) -> None:
    """Наведение и фокус на округе выделяют все его регионы, включая врезки."""
    page.set_viewport_size({"width": 1472, "height": 1024})
    page.goto(f"{site.url}/ru/")
    legend = page.locator(".home-districts")
    central = legend.locator('[data-district="FD-CFO"]')
    moscow = page.locator('.geo-map__region[data-region="RU-MOW"].is-outside-district')
    central.hover()
    expect(page.locator(".geo-map__regions a:not(.is-outside-district)")).to_have_count(18)
    expect(moscow).to_have_count(0)
    page.mouse.move(0, 0)
    expect(page.locator(".is-outside-district")).to_have_count(0)
    central.focus()
    page.keyboard.press("Tab")
    expect(moscow.first).to_be_attached()
    page.keyboard.press("Shift+Tab")
    expect(moscow).to_have_count(0)


def test_home_district_returns_to_legend(
    phone_context: BrowserContext, site: Any, warehouse_committed: Any
) -> None:
    page = phone_context.new_page()
    page.goto(f"{site.url}/ru/")
    legend = page.locator(".home-districts")
    expect(legend.locator("a")).to_have_count(8)
    legend.locator("summary").tap()
    link = legend.locator('[data-district="FD-CFO"]')
    link.tap()
    viewer = page.locator("rl-map-viewer dialog:modal")
    expect(viewer.locator("[data-map-area]")).to_have_value("FD-CFO")
    expect(viewer.locator('.geo-map__regions a[tabindex="0"]')).to_have_count(18)
    viewer.locator("[data-map-reset]").tap()
    expect(viewer.locator("[data-map-area]")).to_have_value("")
    viewer.get_by_role("button", name="Закрыть", exact=True).tap()
    expect(link).to_be_focused()


def test_open_larger_map_then_select_moscow(
    phone_context: BrowserContext, site: Any, warehouse_committed: Any
) -> None:
    page = phone_context.new_page()
    page.goto(f"{site.url}/ru/")
    widget = page.locator("rl-live-map rl-map-viewer")
    expect(widget).to_have_count(1)
    opener = widget.locator("[data-map-open]")
    expect(opener).to_be_visible()
    opener.tap()
    viewer = widget.locator("dialog:modal")
    expect(viewer).to_be_visible()
    expect(viewer.get_by_role("button", name="Закрыть", exact=True)).to_be_focused()
    viewer.locator("[data-map-area]").select_option("0")
    scroll = viewer.locator(".map-viewer__scroll")
    assert scroll.evaluate("e => e.scrollHeight - e.clientHeight <= 1")
    for _ in range(3):
        viewer.get_by_role("button", name="Увеличить масштаб").tap()
    expect(viewer.locator("[data-map-reset]")).to_contain_text(re.compile(r"350\s*%"))
    assert scroll.evaluate("e => e.scrollWidth > e.clientWidth && e.scrollHeight > e.clientHeight")
    start = scroll.evaluate("e => e.scrollLeft")
    viewer.locator('[data-pan="left"]').tap()
    assert scroll.evaluate("e => e.scrollLeft") < start
    viewer.locator('[data-pan="right"]').tap()
    assert scroll.evaluate("e => e.scrollLeft") > 0
    moscow = viewer.locator(".geo-map__inset a[data-region=RU-MOW] use").first
    moscow.scroll_into_view_if_needed()
    point = scroll.evaluate(
        """e => {
            const box = e.getBoundingClientRect();
            for (let y = box.top + 2; y < box.bottom - 2; y += 2) {
                for (let x = box.left + 2; x < box.right - 2; x += 2) {
                    if (document.elementFromPoint(x, y)?.closest('[data-region=RU-MOW]')) {
                        return {x, y};
                    }
                }
            }
        }"""
    )
    assert point is not None
    page.touchscreen.tap(point["x"], point["y"])
    card = page.locator("#region-card:modal")
    expect(card.get_by_role("heading", name="Москва")).to_be_visible()
    card.get_by_role("button", name="Закрыть", exact=True).tap()
    expect(viewer.locator("[data-map-reset]")).to_contain_text(re.compile(r"350\s*%"))
    viewer.get_by_role("button", name="Закрыть", exact=True).tap()
    expect(opener).to_be_focused()
    expect(widget.locator("[data-map-overview] [data-geo-map]")).to_be_visible()


def test_cabinet_is_marked_in_the_mobile_header_and_menu(
    phone_context: BrowserContext, site: Any, registered_user: Any
) -> None:
    open_session(phone_context, site, registered_user)
    page = phone_context.new_page()
    page.goto(f"{site.url}/ru/cabinet/settings/")
    shortcut = page.locator(".app-header__cabinet")
    expect(shortcut).to_be_visible()
    expect(shortcut).to_have_attribute("aria-current", "location")
    page.locator(".app-header__burger").tap()
    menu = page.locator("#mobile-nav")
    expect(menu.locator(".mobile-nav__account")).to_have_attribute("aria-current", "location")
    # Боковое меню доходит до края окна, элементы управления остаются доступны.
    assert menu.evaluate("e => Math.abs(e.getBoundingClientRect().bottom - innerHeight) <= 1")
    expect(menu.get_by_role("button", name="Закрыть меню")).to_be_in_viewport()
    expect(menu.locator(".mobile-nav__link .nav-symbol").first).to_be_visible()
    menu.get_by_role("button", name="Закрыть меню").tap()
    page.goto(f"{site.url}/ru/")
    expect(shortcut).not_to_have_attribute("aria-current", "location")


def test_card_wheel_stops_at_the_last_row(page: Page, site: Any, warehouse_committed: Any) -> None:
    page.set_viewport_size({"width": 384, "height": 540})
    page.goto(f"{site.url}/ru/")
    page.get_by_label("Найти регион", exact=True).select_option("RU-MOW")
    card = page.locator("#region-card:modal")
    expect(card).to_be_visible()
    content = card.locator(".region-card__content")
    content.evaluate("e => { e.scrollTop = e.scrollHeight; }")
    box = content.bounding_box()
    assert box is not None
    before = page.evaluate("scrollY")
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.wheel(0, 520)
    page.evaluate(
        "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
    )
    assert page.evaluate("scrollY") == before


def test_desktop_passport_scrolls_above_the_map(
    page: Page, site: Any, warehouse_committed: Any
) -> None:
    page.set_viewport_size({"width": 1440, "height": 720})
    page.goto(f"{site.url}/ru/")
    page.locator("rl-live-map [data-map-open]").click()
    viewer = page.locator(".map-viewer:modal")
    viewer.locator("[data-map-step='1']").click()
    scroll = viewer.locator(".map-viewer__scroll")
    expect(scroll).to_have_css("cursor", "grab")
    region = viewer.locator(".geo-map__regions a[data-region] use").first
    expect(region).to_have_css("cursor", "pointer")
    frame = scroll.bounding_box()
    assert frame is not None
    x, y = frame["x"] + frame["width"] / 2, frame["y"] + frame["height"] / 2
    start = scroll.evaluate("e => e.scrollLeft")
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 100, y, steps=4)
    expect(scroll).to_have_css("cursor", "grabbing")
    page.mouse.up()
    assert scroll.evaluate("e => e.scrollLeft") > start
    expect(page.locator("#region-card")).not_to_be_visible()
    viewer.locator("[data-map-area]").select_option("0")
    viewer.locator('a[data-region="RU-MOW"][tabindex="0"]').press("Enter")
    card = page.locator("#region-card:modal")
    content = card.locator(".region-card__content")
    expect(card).to_be_visible()
    expect(viewer.locator("a[data-region] title").first).not_to_be_attached()
    content.hover()
    page.mouse.wheel(0, 360)
    page.wait_for_function("() => document.querySelector('.region-card__content').scrollTop > 0")
    assert scroll.evaluate("e => e.scrollTop") == 0
    card.get_by_role("button", name="Закрыть", exact=True).click()
    expect(viewer).to_be_visible()


def test_filter_focus_and_retry(
    phone_context: BrowserContext, site: Any, warehouse_committed: Any
) -> None:
    """Ошибка оставляет прежний результат, а повтор применяет выбранный регион."""
    page = phone_context.new_page()
    address = f"{site.url}/ru/map/"
    page.goto(address)
    opener = page.locator("[data-rail-open]")
    rail = page.locator("#surface-rail")
    close = rail.locator("[data-rail-close]")
    opener.tap()
    expect(rail).to_have_attribute("aria-modal", "true")
    expect(close).to_be_focused()
    page.keyboard.press("Shift+Tab")
    expect(rail.locator(".filter-rail__foot a")).to_be_focused()
    page.keyboard.press("Tab")
    expect(close).to_be_focused()
    expect(page.locator(".app-header")).to_have_attribute("inert", "")

    rail.locator(".territory-list > summary").tap()
    field = rail.locator("#surface-territories input[type=checkbox]").first
    code = field.get_attribute("value")
    before = page.url

    def lost(route: Route) -> None:
        route.abort()

    page.route("**/ru/map/?*", lost)
    field.check()
    notice = rail.locator("[data-filter-error]")
    expect(notice).to_be_visible()
    expect(field).to_be_checked()
    assert page.url == before

    page.unroute("**/ru/map/?*", lost)
    notice.locator("button").tap()
    page.wait_for_url("**/ru/map/?*territory=*")
    assert parse_qs(urlsplit(page.url).query)["territory"] == [code]
    expect(notice).to_be_hidden()

    page.keyboard.press("Escape")
    expect(opener).to_be_focused()
    expect(page.locator(".app-header")).not_to_have_attribute("inert", "")
    page.route("**/ru/compare/?*", lost)
    page.locator(".tabs--surface a").nth(1).tap()
    tab_error = page.locator(".workspace__content > [data-filter-error]")
    expect(tab_error).to_be_visible()
    assert urlsplit(page.url).path == "/ru/map/"
    page.unroute("**/ru/compare/?*", lost)
    tab_error.locator("button").tap()
    page.wait_for_url("**/compare/?*territory=*")
    assert parse_qs(urlsplit(page.url).query)["territory"] == [code]
    page.go_back()
    assert parse_qs(urlsplit(page.url).query)["territory"] == [code]


def test_distribution_keeps_selected_dots_apart(
    page: Page, site: Any, warehouse_committed: Any
) -> None:
    """Расстояния считаем по экранным координатам после округления шкалы и смены ширины."""
    page.set_viewport_size({"width": 390, "height": 840})
    page.goto(f"{site.url}/ru/distribution/?series=Y477110418:00&territory=RU-MOW")
    chart = page.locator("rl-chart.chart--strip")
    chart.scroll_into_view_if_needed()
    for width in (390, 1440, 320):
        page.set_viewport_size({"width": width, "height": 840})
        page.wait_for_function(
            """() => {
              const el = document.querySelector("rl-chart.chart--strip");
              return el.instance?.getWidth() === el.clientWidth;
            }"""
        )
        points = chart.evaluate(
            """el => {
              const chart = el.instance;
              const series = chart.getOption().series[0];
              return series.data.map(item => [
                ...chart.convertToPixel({seriesIndex: 0}, item.value),
                (item.symbolSize ?? series.symbolSize) / 2 +
                  (item.itemStyle.borderWidth ?? series.itemStyle.borderWidth) / 2,
              ]);
            }"""
        )
        assert len({point[2] for point in points}) == 2
        for index, (x, y, r) in enumerate(points):
            for other_x, other_y, other_r in points[:index]:
                assert (x - other_x) ** 2 + (y - other_y) ** 2 >= (r + other_r) ** 2, width


def test_distribution_opens_at_the_top_after_scrolling_during_load(
    phone_context: BrowserContext, site: Any, warehouse_committed: Any
) -> None:
    page = phone_context.new_page()
    page.goto(f"{site.url}/ru/table/")

    def scroll_before_response(route: Route) -> None:
        page.evaluate(
            "window.scrollTo({top: document.documentElement.scrollHeight, behavior: 'instant'})"
        )
        route.continue_()

    page.route("**/ru/distribution/?*", scroll_before_response)
    page.locator(".tabs--surface").get_by_role("link", name="Распределение").tap()
    page.wait_for_url("**/ru/distribution/?*")
    current = page.locator(".tabs--surface [aria-current=page]")
    expect(current).to_have_text("Распределение")
    expect(current).to_be_focused()
    page.wait_for_function("window.scrollY < 8")
    page.wait_for_load_state("networkidle")


def test_series_picker_can_retry_in_the_open_panel(
    phone_context: BrowserContext, site: Any, warehouse_committed: Any
) -> None:
    page = phone_context.new_page()
    endpoint = "**/picker/series/options/**"

    def unavailable(route: Route) -> None:
        route.abort("internetdisconnected")

    page.route(endpoint, unavailable)
    page.goto(f"{site.url}/ru/map/")
    page.locator("[data-rail-open]").tap()
    picker = page.locator("#surface-rail rl-combobox[data-source]")
    picker.locator(".combobox__trigger").tap()
    expect(picker.locator(".combobox__count")).to_have_text("Не удалось загрузить перечень")
    retry = picker.get_by_role("button", name="Повторить", exact=True)
    expect(retry).to_be_visible()
    page.unroute(endpoint, unavailable)
    retry.tap()
    expect(picker.locator(".combobox__count")).to_contain_text("всего:")
    expect(picker.locator(".combobox__trigger")).to_have_attribute("aria-expanded", "true")
    expect(retry).to_be_hidden()


def test_map_through_table_on_phone(
    phone_context: BrowserContext, site: Any, warehouse_committed: Any
) -> None:
    """Поиск у карты открывает нужное поле, таблица показывает выбранный год."""
    page = phone_context.new_page()
    page.goto(f"{site.url}/ru/map/")
    search_map = page.locator("[data-rail-focus]")
    search_map.tap()
    expect(page.locator(".territory-search input")).to_be_focused()
    page.locator("[data-rail-close]").tap()
    expect(search_map).to_be_focused()
    page.locator(".tabs--surface a").nth(4).tap()
    year_table = page.locator("[data-year-table]")
    expect(year_table).to_have_attribute("data-year-ready", "")
    expect(year_table.locator("thead th:visible")).to_have_count(2)
    where = year_table.locator("tbody tr:visible").first
    selected = where.locator(".is-current").inner_text()
    where.locator("[data-year-history] summary").tap()
    expect(where.locator("[data-year-history] dt").nth(1)).to_be_visible()
    assert selected == where.locator(".is-current").inner_text()
    year_table.locator("[data-year-mode]").tap()
    expect(year_table.locator("thead th:visible").nth(2)).to_be_visible()
    assert selected == where.locator(".is-current").inner_text()
    page.set_viewport_size({"width": 1440, "height": 900})
    expect(year_table.locator(".year-table-tools")).to_be_visible()
    expect(year_table.locator("[data-year-mode]")).to_have_attribute("aria-expanded", "true")


def test_tablet_filters_stay_near_the_map(
    phone_context: BrowserContext, site: Any, warehouse_committed: Any
) -> None:
    page = phone_context.new_page()
    page.set_viewport_size({"width": 820, "height": 1000})
    page.goto(f"{site.url}/ru/map/")
    opener = page.locator("[data-rail-open]")
    expect(opener).to_be_in_viewport()
    opener.tap()
    rail = page.locator("#surface-rail")
    expect(rail).to_have_attribute("aria-modal", "true")
    expect(rail.locator("[data-rail-close]")).to_be_focused()
    selector = rail.locator(".combobox__trigger")
    selector.tap()
    options = rail.locator(".combobox__panel")
    expect(options).to_be_in_viewport()
    assert options.evaluate("e => getComputedStyle(e).position") == "static"
    rail.locator(".combobox__search input").press("Escape")
    expect(options).to_be_hidden()
    expect(rail.locator("[data-rail-close]")).to_be_in_viewport()
    page.set_viewport_size({"width": 1280, "height": 900})
    expect(opener).to_be_hidden()
    expect(rail).to_be_visible()
    expect(rail).not_to_have_attribute("aria-modal", "true")


@pytest.mark.parametrize("width", [320, 1280])
def test_table_periods_keep_the_search(
    phone_context: BrowserContext, site: Any, warehouse_committed: Any, width: int
) -> None:
    page = phone_context.new_page()
    page.set_viewport_size({"width": width, "height": 720})
    page.goto(f"{site.url}/ru/table/?year=2024")
    section = page.locator("[data-year-table]")
    expect(section).to_have_attribute("data-year-ready", "")
    period = section.locator("[data-year-period]")
    previous = period.input_value()
    year = period.locator("option").last.get_attribute("value")
    assert year is not None
    assert int(year) > int(previous)
    search = section.locator("[data-year-search]")
    name = section.locator("[data-year-name]").first.inner_text()
    search.fill(name)
    period.select_option(year)
    page.wait_for_url("**/table/?*year=" + year + "*")
    expect(search).to_have_value(name)
    expect(section.locator("thead .is-current")).to_have_text(year)
    expect(section.locator("tbody tr:visible")).to_have_count(1)

    comparison = section.locator("[data-year-comparison]")
    comparison.select_option(previous)
    expect(section.locator("thead th:visible")).to_have_count(3)
    expect(section.locator("thead .is-comparison")).to_have_text(previous)

    wrapper = section.locator(".year-table-wrapper")
    assert wrapper.evaluate("e => e.scrollWidth - e.clientWidth") <= 1
    section.locator("[data-year-mode]").click()
    expect(section.locator("[data-year-mode]")).to_have_attribute("aria-expanded", "true")
    expect(section.locator("tbody tr:visible")).to_have_count(1)


@pytest.mark.parametrize("width", [320, 1536])
def test_full_table_keeps_year_and_position(
    phone_context: BrowserContext, site: Any, warehouse_committed: Any, width: int
) -> None:
    """Выбранный год виден целиком, после смены периода выход возвращает к таблице."""
    page = phone_context.new_page()
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(f"{site.url}/ru/table/?year=2024&table_mode=all")
    section = page.locator("[data-year-ready]")
    expect(section).to_be_visible()
    page.evaluate("document.fonts.ready")
    page.locator("[data-page-jump]").click()
    wrapper = section.locator(".year-table-wrapper")
    if width == 320:
        expect(section.locator("[data-year-pager]")).to_be_visible()
        left = wrapper.evaluate("e => e.scrollLeft")
        section.locator('[data-year-step="-1"]').tap()
        assert wrapper.evaluate("e => e.scrollLeft") < left
        section.locator("[data-year-jump]").tap()
    assert wrapper.evaluate("e => e.scrollWidth - e.clientWidth - e.scrollLeft") <= 1

    opener = section.locator("[data-year-open]")
    start = opener.bounding_box()
    assert start
    opener.click()
    dialog = section.locator(".year-dialog")
    expect(dialog).to_be_visible()
    page.evaluate(
        """() => document.addEventListener('htmx:beforeTransition', event => {
            if (event.detail.target.id === 'surface-main') {
                window.yearTransition = !event.defaultPrevented;
            }
        })"""
    )
    year = dialog.locator("[data-year-period]")
    previous = year.locator("option").last.get_attribute("value")
    assert previous and previous != year.input_value()
    year.select_option(previous)
    expect(dialog.locator("thead .is-current")).to_have_text(previous)
    assert page.evaluate("window.yearTransition") is False
    name = dialog.locator("[data-year-name]").first.inner_text()
    dialog.locator("[data-year-search]").fill(name)
    if width == 320:
        dialog.locator("[data-dialog-close]").tap()
    else:
        page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    # Поздний ответ на смену года не должен повторно открывать окно.
    page.wait_for_url(lambda url: parse_qs(urlsplit(url).query).get("year") == [previous])
    page.wait_for_load_state("networkidle")
    expect(dialog).to_be_hidden()
    expect(opener).to_be_focused()
    expect(section.locator("[data-year-search]")).to_have_value(name)
    end = opener.bounding_box()
    assert end and abs(start["y"] - end["y"]) < 48


@pytest.mark.parametrize(("width", "height"), [(320, 568), (390, 776)])
def test_table_header_does_not_cover_the_contents(
    phone_context: BrowserContext, site: Any, width: int, height: int
) -> None:
    page = phone_context.new_page()
    page.emulate_media(reduced_motion="reduce")
    page.set_viewport_size({"width": width, "height": height})
    page.goto(f"{site.url}/ru/terms/")
    toc = page.locator(".reading-toc")
    picker = toc.locator("select")
    table = page.locator(".terms__sources")
    expect(picker).to_be_visible()
    expect(table).to_have_attribute("data-scroll-watch", "")
    page.wait_for_function(
        "document.querySelector('.terms__sources').matches('[data-fits], [data-scroll-focus]')"
    )
    header = table.locator("thead th").first

    for near_end in (False, True):
        table.evaluate(
            """(table, nearEnd) => {
                const bounds = table.getBoundingClientRect();
                const toc = document.querySelector('.reading-toc').getBoundingClientRect();
                const crumbs = document.querySelector('#breadcrumbs').getBoundingClientRect();
                const tocBottom = crumbs.bottom + toc.height;
                const offset = nearEnd ? bounds.bottom - 16 : bounds.top + 80;
                window.scrollBy({top: offset - tocBottom, behavior: 'instant'});
            }""",
            near_end,
        )
        if not near_end and table.get_attribute("data-fits") is not None:
            assert header.evaluate("e => e.getBoundingClientRect().top") >= toc.evaluate(
                "e => e.getBoundingClientRect().bottom - 1"
            )
        assert picker.evaluate(
            """e => {
                const box = e.getBoundingClientRect();
                const center = box.left + box.width / 2;
                return [0.2, 0.5, 0.8].every(part =>
                    document.elementFromPoint(center, box.top + box.height * part) === e);
            }"""
        )

    picker.select_option("#calculations")
    page.wait_for_url("**/#calculations")
    expect(page.locator("#terms-calculations")).to_be_in_viewport()


def test_formulas_scroll_inside_the_methodology(phone_context: BrowserContext, site: Any) -> None:
    call_command("seed_content", verbosity=0)
    page = phone_context.new_page()
    page.set_viewport_size({"width": 320, "height": 720})
    page.goto(f"{site.url}/ru/methodology/")
    toc = page.locator(".methodology__toc")
    toc.get_by_role("button", name="Содержание").tap()
    dialog = page.get_by_role("dialog", name="Содержание методики")
    expect(dialog).to_be_visible()
    assert toc.evaluate("e => getComputedStyle(e).overflowY") == "visible"
    listing = dialog.locator(".methodology__toc-scroll")
    assert listing.evaluate("e => e.scrollWidth - e.clientWidth") <= 1
    assert listing.evaluate("e => e.scrollHeight > e.clientHeight")
    entry = dialog.get_by_role("link").last
    section = entry.get_attribute("href")
    assert section is not None
    entry.tap()
    page.wait_for_url("**/" + section)
    expect(dialog).not_to_be_visible()
    expect(page.locator(section)).to_be_in_viewport()
    page.go_back()
    expect(toc.get_by_role("button", name="Содержание")).to_be_in_viewport()
    expect(dialog).not_to_be_visible()
    formulas = page.locator(".methodology__formula-content")
    expect(formulas.first.locator("math")).to_be_visible()
    assert formulas.evaluate_all("nodes => nodes.some(e => e.scrollWidth > e.clientWidth)")
    assert page.evaluate("document.documentElement.scrollWidth") == 320
    scrollable = page.locator(".methodology__formula-content[data-scroll-focus]").first
    expect(scrollable).to_have_attribute("role", "region")
    assert scrollable.get_attribute("aria-label")
    scrollable.focus()
    expect(scrollable).to_be_focused()


def test_correlation_pair_keeps_the_matrix_in_view(
    phone_context: BrowserContext, site: Any, warehouse_committed: Any
) -> None:
    page = phone_context.new_page()
    page.emulate_media(reduced_motion="reduce")
    page.goto(f"{site.url}/ru/analytics/correlation/")
    first = page.locator("#pair-x")
    second = page.locator("#pair-y")
    initial = (first.input_value(), second.input_value())
    second.select_option(initial[0])
    expect(first).to_have_value(initial[1])
    expect(second).to_have_value(initial[0])
    page.wait_for_url(lambda url: parse_qs(urlsplit(url).query).get("y") == [initial[0]])
    page.wait_for_load_state("networkidle")
    pair_url = page.url
    expect(page.locator("#correlation-scatter")).to_be_visible()

    matrix = page.locator("#correlation-heatmap")
    matrix.evaluate("e => e.scrollIntoView({block: 'center'})")
    expect(matrix.locator("canvas").first).to_be_visible()
    matrix.evaluate("() => document.fonts.ready.then(() => undefined)")
    cell = matrix.evaluate(
        """(el, previous) => {
            const chart = echarts.getInstanceByDom(el);
            const series = chart.getOption().series;
            const differs = (item) => item.pick.some((id, axis) => id !== previous[axis]);
            const index = series.findIndex((part) => part.data.some(differs));
            const point = series[index].data.find(differs);
            const pixel = chart.convertToPixel({seriesIndex:index}, point.value.slice(0, 2));
            return {pixel, pair:point.pick};
        }""",
        list(reversed(initial)),
    )
    before = matrix.bounding_box()
    assert before is not None
    page.touchscreen.tap(before["x"] + cell["pixel"][0], before["y"] + cell["pixel"][1])
    expect(page).not_to_have_url(pair_url)
    page.wait_for_load_state("networkidle")
    expect(first).to_have_value(cell["pair"][0])
    expect(second).to_have_value(cell["pair"][1])
    after = matrix.bounding_box()
    assert after is not None and abs(after["y"] - before["y"]) <= 8

    page.go_back()
    expect(page).to_have_url(pair_url)
    expect(first).to_have_value(initial[1])
    expect(second).to_have_value(initial[0])


def test_scatter_search_choices_and_empty_state(
    phone_context: BrowserContext, site: Any, warehouse_committed: Any
) -> None:
    page = phone_context.new_page()
    page.goto(f"{site.url}/en/analytics/correlation/")
    panel = page.locator(".scatter-inspect:has(+ #correlation-scatter)")
    search = panel.get_by_role("combobox", name="Find a region on the chart")
    search.fill("no region matches this")
    expect(panel.get_by_text("Nothing found", exact=True)).to_be_visible()
    search.fill("Moscow")
    option = panel.get_by_role("option", name="Moscow Oblast", exact=True)
    expect(option).to_be_visible()
    name = option.inner_text()
    option.tap()
    expect(search).to_have_value(name)
    expect(search).to_have_attribute("aria-expanded", "false")
    expect(panel.locator(".scatter-inspect__values")).to_contain_text(name)


def test_timeline_year_changes_the_full_result(
    page: Page, site: Any, warehouse_committed: Any
) -> None:
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(f"{site.url}/ru/compare/?year=2024")
    chart = page.locator("rl-chart[data-shared-year]")
    controls = page.locator("[data-timeline-period-controls]")
    values = page.locator("[data-timeline-controls]")
    expect(controls).to_be_visible()
    previous_year = int(values.get_attribute("data-year") or "0") - 1
    before = page.url
    period = controls.get_by_role("combobox")
    option = period.get_by_role("option", name=str(previous_year), exact=True)
    expect(option).to_have_count(1)
    year_request = f"**/compare/?*year={previous_year}*"
    page.route(year_request, lambda route: route.fulfill(status=503))
    period.select_option(label=str(previous_year))
    expect(page.locator("[data-filter-error]:visible").first).to_be_visible()
    expect(page.locator("#surface-year")).to_have_value(str(previous_year + 1))
    expect(values).to_have_attribute("data-year", str(previous_year + 1))
    page.unroute(year_request)
    page.locator("[data-filter-retry]:visible").first.click()
    page.wait_for_url(lambda url: parse_qs(urlsplit(url).query).get("year") == [str(previous_year)])
    expect(values).to_have_attribute("data-year", str(previous_year))
    expect(page.locator("#surface-year")).to_have_value(str(previous_year))
    expect(chart.locator("canvas").first).to_be_visible()
    assert chart.evaluate(
        """(el, year) => el.instance.getOption().series.some(line =>
          line.markLine?.data.some(mark =>
            mark.lineStyle?.type === 'dotted' && mark.xAxis === year))""",
        str(previous_year),
    )
    mini = page.locator(".timeline-multiples")
    mini.locator("summary").click()
    path = mini.locator(".multiples-cell__line path").first
    expect(path).to_have_css("fill", "none")
    assert path.evaluate("e => getComputedStyle(e).stroke") != "none"
    arrow = controls.locator("[data-period-after]")
    arrow.focus()
    arrow.evaluate(
        "e => window.scrollBy({top: e.getBoundingClientRect().top - 260, behavior: 'instant'})"
    )
    before_y = arrow.evaluate("e => e.getBoundingClientRect().top")
    arrow.press("Enter")
    expect(values).to_have_attribute("data-year", str(previous_year + 1))
    page.wait_for_function(
        """y => Math.abs(document.querySelector('[data-period-after]').getBoundingClientRect().top
                       - y) <= 3""",
        arg=before_y,
    )
    expect(arrow).to_be_focused()
    page.go_back()
    expect(values).to_have_attribute("data-year", str(previous_year))
    page.go_back()
    expect(page).to_have_url(before)


def test_year_control_skips_gaps(page: Page, site: Any, warehouse_committed: Any) -> None:
    """Во время перебора и при ручном выборе адрес и подпись совпадают с картой."""
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(f"{site.url}/ru/map/")
    # До загрузки модуля обычный range шагает по всем календарным годам.
    year = page.locator("rl-time-slider:defined #surface-year")
    expect(year).to_be_visible()
    # На тестовом складе годы подряд. Убираем предпоследнюю засечку до привязки.
    last = year.evaluate("""el => {
        const slider = el.closest('rl-time-slider');
        const clone = slider.cloneNode(true);
        clone.querySelector('option:nth-last-child(2)').remove();
        slider.replaceWith(clone);
        return Number(el.max);
    }""")
    year.press("End")
    year.press("ArrowLeft")
    expect(page.locator(".surface-head h1")).to_contain_text(str(last - 2))
    expect(year).to_have_value(str(last - 2))
    assert parse_qs(urlsplit(page.url).query)["year"] == [str(last - 2)]
    play = page.locator("[data-time-play]")
    play.click()
    expect(page.locator(".surface-head h1")).to_contain_text(str(last))
    expect(play).to_have_attribute("aria-pressed", "false")
    expect(year).to_have_value(str(last))


def test_tile_map_overview_and_legend(
    phone_context: BrowserContext, site: Any, warehouse_committed: Any
) -> None:
    page = phone_context.new_page()
    page.goto(f"{site.url}/ru/map/?mode=tiles")
    wrapper = page.locator(".tile-map-wrapper")
    zoom = page.locator("[data-tile-zoom]")
    expect(zoom).to_be_visible()
    assert wrapper.evaluate("el => el.scrollWidth <= el.clientWidth")
    zoom.tap()
    assert wrapper.evaluate("el => el.scrollWidth > el.clientWidth")
    zoom.tap()
    legend = page.locator("[data-legend-class]").first
    legend.tap()
    expect(legend).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".tile-map .is-muted").first).to_be_visible()
    legend.tap()
    expect(page.locator(".tile-map .is-muted")).to_have_count(0)


def test_chart_library_retry_preserves_selection(
    page: Page, site: Any, warehouse_committed: Any
) -> None:
    library = "**/echarts*.js*"
    page.route(library, lambda route: route.fulfill(status=503))
    page.goto(f"{site.url}/ru/distribution/?year=2023")
    chart = page.locator("rl-chart.chart--strip")
    chart.scroll_into_view_if_needed()
    retry = chart.get_by_role("button", name="Повторить")
    expect(retry).to_be_visible()
    year = page.locator("#surface-year").input_value()
    page.unroute(library)
    retry.click()
    expect(chart.locator("canvas").first).to_be_visible()
    expect(retry).to_have_count(0)
    expect(page.locator("#surface-year")).to_have_value(year)
