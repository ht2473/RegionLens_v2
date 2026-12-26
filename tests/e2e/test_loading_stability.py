"""Положение фильтров и вкладок при долгом ответе, повторе и смене запроса."""

from __future__ import annotations

from time import monotonic
from typing import Any

import pytest
from playwright.sync_api import BrowserContext, Page, Route, expect

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def _positions(page: Page) -> list[float]:
    """Измерить верх первого фильтра, холста и заголовка рабочей области."""
    return page.evaluate(
        """() => ['.filter-rail__group', '[data-filter-result]', '.tabs--surface, .tool-subject']
          .map(selector => document.querySelector(selector).getBoundingClientRect().top)"""
    )


def _hold_requests(page: Page, endpoint: str) -> list[Route]:
    """Задержать ответы до проверки экрана в состоянии ожидания."""
    requests: list[Route] = []

    def hold(route: Route) -> None:
        requests.append(route)

    page.route(endpoint, hold)
    return requests


@pytest.mark.parametrize("width", (320, 390))
def test_admin_menu_loading(page: Page, site: Any, admin_panel_client: Any, width: int) -> None:
    """Панель не сдвигается, когда подключается сворачивание разделов на телефоне."""
    from django.conf import settings

    name = settings.SESSION_COOKIE_NAME
    page.context.add_cookies(
        [{"name": name, "value": admin_panel_client.cookies[name].value, "url": site.url}]
    )
    page.set_viewport_size({"width": width, "height": 844})
    module = "**/js/ui/fold.js"
    pending = _hold_requests(page, module)
    with page.expect_request(module):
        page.goto(f"{site.url}/ru/manage/", wait_until="commit")
    menu = page.locator(".admin-sections")
    menu.locator("summary").wait_for()
    expect(menu.locator("nav")).to_be_hidden()
    offset = """el => document.querySelector('.admin__content').getBoundingClientRect().top
        - el.getBoundingClientRect().top"""
    before = menu.evaluate(offset)
    pending.pop().continue_()
    expect(menu).to_have_attribute("data-folded", "")
    assert menu.evaluate(offset) == before
    menu.locator("summary").click()
    expect(menu.locator("nav a").last).to_be_visible()


def test_admin_filters(page: Page, site: Any, admin_panel_client: Any) -> None:
    """Отбор служб остаётся в адресе, вход в журнал выбирает только ошибки."""
    from django.conf import settings

    from apps.warehouse.models import EtlRun

    name = settings.SESSION_COOKIE_NAME
    page.context.add_cookies(
        [{"name": name, "value": admin_panel_client.cookies[name].value, "url": site.url}]
    )
    EtlRun.objects.create(status=EtlRun.Status.FAILED)
    EtlRun.objects.create(status=EtlRun.Status.SUCCESS)
    url = f"{site.url}/ru/manage/"
    page.goto(url)
    page.locator("#health-all").click()
    expect(page).to_have_url(url + "?show=all")
    page.reload()
    expect(page.locator("#health-all")).to_have_attribute("aria-current", "true")
    with page.expect_response(lambda response: response.url == url + "?show=all"):
        page.locator("#refresh-health").click()
    expect(page.locator("#health-all")).to_have_attribute("aria-current", "true")
    page.locator("#health-issues").click()
    expect(page).to_have_url(url)
    page.locator(".admin-attention__item--history").click()
    expect(page).to_have_url(url + "data/?runs=failed#load-history")
    expect(page.locator("#load-history tbody tr")).to_have_count(1)
    page.locator("#load-history .admin-tabs a").first.click()
    expect(page.locator("#load-history tbody tr")).to_have_count(2)


@pytest.mark.parametrize(("width", "region"), [(1480, None), (390, None), (320, "RU-KHM")])
def test_settings_loading(
    page: Page, site: Any, registered_user: Any, width: int, region: str | None
) -> None:
    """Поиск по регионам не сдвигает кнопку сохранения при загрузке настроек."""
    from apps.catalog.models import Territory
    from tests.e2e.conftest import open_session

    if region:
        registered_user.region = Territory.objects.get(code=region)
        registered_user.save(update_fields=["region"])
    open_session(page.context, site, registered_user)
    page.set_viewport_size({"width": width, "height": 864})
    module = "**/js/elements/combobox.js"
    pending = _hold_requests(page, module)
    with page.expect_request(module):
        page.goto(f"{site.url}/ru/cabinet/settings/", wait_until="domcontentloaded")
    current = page.locator('.settings__toc [aria-current="location"]')
    expect(current).to_have_attribute("href", "#settings-profile")
    save = page.locator('form[action$="/profile/"] button[type=submit]')
    offset = """el => el.getBoundingClientRect().top
        - document.querySelector('[data-region-picker]').getBoundingClientRect().top"""
    top = save.evaluate(offset)
    pending.pop().continue_()
    trigger = page.locator("[data-region-picker] .combobox__trigger")
    expect(trigger).to_be_visible()
    if region:
        expect(trigger).to_contain_text("Югра")
    assert save.evaluate(offset) == top
    page.locator('.settings__toc a[href="#settings-security"]').click()
    expect(current).to_have_attribute("href", "#settings-security")


def test_tab_loading_and_retry(page: Page, site: Any, warehouse_committed: Any) -> None:
    """Долгая загрузка не сдвигает вкладки, ошибка и возврат не оставляют статус."""
    page.set_viewport_size({"width": 1480, "height": 864})
    page.goto(f"{site.url}/ru/rankings/", wait_until="networkidle")
    page.evaluate("document.fonts.ready")
    endpoint = "**/ru/distribution/?*"
    requests = _hold_requests(page, endpoint)
    before = _positions(page)
    page.locator('[data-surface-tab][href*="/distribution/"]').click()
    status = page.locator("[data-filter-loading]")
    expect(status).to_have_role("status")
    expect(status).to_be_visible()
    expect(status).to_have_css("position", "fixed")
    expect(page.locator("#surface")).to_have_attribute("aria-busy", "true")
    assert _positions(page) == before

    requests.pop().fulfill(status=503)
    expect(status).to_have_count(0)
    expect(page.locator("[data-filter-error]:visible")).to_have_count(1)
    page.unroute(endpoint)
    page.locator("[data-filter-retry]:visible").click()
    page.wait_for_url(endpoint)
    expect(page.locator("[data-surface-tab][aria-current=page]")).to_be_focused()
    expect(page.locator("#surface-rail rl-combobox").first).to_have_js_property("loaded", True)
    page.go_back(wait_until="networkidle")
    expect(page.locator(".tabs--surface [aria-current=page]")).to_have_text("Рейтинг")
    expect(page.locator("[data-filter-loading], #surface[aria-busy]")).to_have_count(0)


def test_sheet_loading_replaced_request(
    phone_context: BrowserContext, site: Any, warehouse_committed: Any
) -> None:
    """При смене года статус доступен над листом до ответа на последний запрос."""
    page = phone_context.new_page()
    page.emulate_media(reduced_motion="reduce")
    page.goto(f"{site.url}/en/analytics/inequality/")
    page.evaluate("document.fonts.ready")
    page.locator("[data-rail-open]").tap()
    year = page.locator("#inequality-year")
    years = year.locator("option").evaluate_all("options => options.map(o => o.value)")
    current = year.input_value()
    first, last = [value for value in years if value != current][:2]
    requests = _hold_requests(page, "**/en/analytics/inequality/?*")
    before = _positions(page)
    year.select_option(first)
    status = page.locator("#live-status[data-filter-loading]")
    expect(status).to_be_visible()
    expect(status).to_have_text("Applying settings…")
    expect(page.locator("#analytics-indicator")).to_be_hidden()
    assert not status.evaluate("el => el.closest('[inert]') !== null")
    assert _positions(page) == before

    year.select_option(last)
    expect(status).to_be_visible()
    requests[0].fulfill(status=503)
    expect(page.locator("[data-filter-error]:visible")).to_have_count(0)
    requests[1].continue_()
    page.wait_for_url(f"**/inequality/?*year={last}*")
    expect(page.locator(".tool-subject__meta")).to_contain_text(last)
    expect(status).to_have_count(0)
    expect(page.locator("#analytics-rail")).to_have_attribute("aria-modal", "true")
    expect(year).to_have_value(last)


def test_region_picker_before_load(
    page: Page, site: Any, registered_user: Any, warehouse_committed: Any
) -> None:
    """После ранней отправки формы фокус переходит со списка регионов в поиск."""
    from tests.e2e.conftest import open_session

    open_session(page.context, site, registered_user)
    module = "**/js/elements/combobox.js*"
    pending = _hold_requests(page, module)
    with page.expect_request(module):
        page.goto(f"{site.url}/ru/cabinet/", wait_until="domcontentloaded")
    panel = page.locator("[data-region-picker]")
    page.locator(".region-pick button[type=submit]").click()
    expect(panel.locator("select")).to_be_focused()
    pending.pop().continue_()
    expect(panel.locator("input[type=search]")).to_be_focused()


@pytest.mark.parametrize("width", (320, 390, 1480))
def test_first_paint(
    page: Page, site: Any, warehouse_committed: Any, registered_user: Any, width: int
) -> None:
    """Сравнить положение элементов до загрузки модулей и после инициализации."""
    from tests.e2e.conftest import open_session

    open_session(page.context, site, registered_user)
    page.set_viewport_size({"width": width, "height": 864})
    module = "**/js/app.js*"
    pending = _hold_requests(page, module)
    header = None
    for path, target, ready in (
        ("", ".journey__strip", ".journey__pick"),
        ("regions/", ".regions-head", "[data-map-open]"),
        ("regions/brianskaia-oblast/", ".portrait-bars", ".portrait-caption select"),
        ("indicators/", ".catalog-contents", "[data-toc-picker-ready]"),
        ("own-data/", ".desk-drop__more", "[data-file-drop-fallback][hidden]"),
        ("map/", ".map-regions", "[data-map-open]"),
        ("distribution/", ".class-legend", ".chart-save-group"),
        ("table/", ".year-table-wrapper", "[data-year-ready]"),
    ):
        with page.expect_request(module):
            page.goto(f"{site.url}/ru/{path}", wait_until="commit")
        page.locator("footer").first.wait_for(state="attached")
        # WebKit разрешает fonts.ready только после завершения загрузки модуля.
        # wait_for_function выполняет eval, который запрещён политикой страницы.
        page.evaluate("document.body.offsetHeight")  # Раскладка запускает загрузку шрифтов.
        deadline = monotonic() + 30
        while page.evaluate("document.fonts.status") != "loaded":
            assert monotonic() < deadline, f"Не загрузились шрифты на /ru/{path}"
            page.wait_for_timeout(25)
        box = """el => {
            const { x, y, height } = el.getBoundingClientRect();
            return [x, y, height];
        }"""
        anchor = page.locator(target).first
        before = anchor.evaluate(box)
        pending.pop().continue_()
        page.wait_for_load_state("load")
        page.locator(ready).first.wait_for(state="attached" if path == "own-data/" else "visible")
        page.evaluate("document.fonts.ready")
        after = anchor.evaluate(box)
        # Высота всей таблицы зависит от режима прокрутки, важен её верхний край.
        count = 2 if path == "table/" else 3
        assert after[:count] == pytest.approx(before[:count], abs=1), path
        if width > 1024:
            left = page.locator(".main-nav__link").first.evaluate(box)[0]
            if header is None:
                header = left
            assert left == pytest.approx(header, abs=1), path


@pytest.mark.parametrize("failure", ["disabled", "network"])
def test_without_scripts(
    browser: Any, site: Any, warehouse_committed: Any, registered_user: Any, failure: str
) -> None:
    """Без сценариев остаются ссылки оглавления, все годы и ручная отправка файла."""
    from tests.e2e.conftest import open_session

    with browser.new_context(
        java_script_enabled=failure != "disabled", viewport={"width": 390, "height": 844}
    ) as ctx:
        open_session(ctx, site, registered_user)
        page = ctx.new_page()
        if failure == "network":
            page.route("**/js/app.js*", lambda route: route.abort())
        page.goto(f"{site.url}/ru/indicators/")
        expect(page.locator(".catalog-index a").first).to_be_visible()
        page.goto(f"{site.url}/ru/table/")
        expect(page.locator("[data-column-year]").first).to_be_visible()
        expect(page.locator(".year-table-tools")).to_be_hidden()
        page.goto(f"{site.url}/ru/own-data/")
        expect(page.locator("[data-file-drop-fallback] button")).to_be_visible()
