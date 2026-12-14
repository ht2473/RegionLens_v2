"""Проверка настроек и скачанного отчёта, включая работу без сети."""

from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import BrowserContext, Page, expect

from tests.e2e.conftest import open_session

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def test_overview_and_help(
    phone_context: BrowserContext, site: Any, registered_user: Any, warehouse_committed: Any
) -> None:
    open_session(phone_context, site, registered_user)
    page = phone_context.new_page()
    page.goto(f"{site.url}/ru/cabinet/")
    panel = page.locator("#overview-options")
    panel.locator("summary").tap()
    panel.locator("[name=first]").select_option("news")
    panel.locator("[name=table]").select_option("all")
    panel.locator('[value="surface:table"]').check()
    panel.locator("button[type=submit]").first.tap()
    expect(page.locator("nav.cabinet-shortcuts")).to_be_visible()
    page.reload()
    expect(page.locator(".cabinet__content .page-section").first).to_have_attribute(
        "aria-labelledby", "overview-news"
    )
    for width in (320, 390, 1440):
        page.set_viewport_size({"width": width, "height": 776})
        help_button = page.locator("#overview-news .hint")
        gap = help_button.evaluate(
            "e=>e.getBoundingClientRect().left-e.previousElementSibling.getBoundingClientRect().right"
        )
        assert 0 < gap <= 12
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.set_viewport_size({"width": 390, "height": 776})
    page.locator("nav.cabinet-shortcuts a").tap()
    expect(page.locator("[data-year-mode]")).to_have_attribute("aria-expanded", "true")


def test_table_file(page: Page, site: Any, warehouse_committed: Any, tmp_path: Path) -> None:
    page.goto(f"{site.url}/ru/table/")
    table = page.locator("[data-year-ready]")
    name = table.locator("[data-year-name]").first.inner_text()
    table.locator("[data-year-search]").fill(name)
    table.locator("[data-year-comparison]").select_option(index=1)
    expect(table.locator("tbody tr:visible")).to_have_count(1)
    page.locator('[popovertarget="share-menu"]').click()
    page.goto(page.locator("#share-view-url").input_value())
    expect(table.locator("[data-year-search]")).to_have_value(name)
    page.locator('[popovertarget="export-menu"]').click()
    link = page.locator('#export-menu [href*="format=html"]')
    page.route("**/documents/**", lambda route: route.fulfill(status=429), times=1)
    await_error = page.locator("[data-document-status]")
    link.click()
    expect(await_error).to_contain_text("Слишком много")
    with page.expect_download() as download:
        link.click()
    file = tmp_path / "table.html"
    download.value.save_as(file)
    page.context.set_offline(True)
    try:
        page.goto(file.as_uri())
        expect(page.locator(".bars summary")).to_have_count(1)
        expect(page.locator(".bar-head")).to_contain_text(name)
        page.set_viewport_size({"width": 320, "height": 640})
        for field in page.locator(".controls select:visible").all():
            assert field.evaluate(
                """field => {
                    const box = field.getBoundingClientRect();
                    const arrow = getComputedStyle(field.parentElement, '::after');
                    return box.left >= 0 && box.right <= innerWidth &&
                        parseFloat(arrow.right) > 0 &&
                        parseFloat(getComputedStyle(field).paddingRight) >
                            parseFloat(arrow.right) + parseFloat(arrow.width);
                }"""
            )
        page.locator(".sort").select_option("desc")
        page.locator("nav a").click()
        expect(page.locator("h1")).to_be_in_viewport()
        page.locator(".bars summary").click()
        expect(page.locator(".history > div")).to_have_count(2)
        page.locator(".numbers summary").click()
        expect(page.locator(".numbers tbody tr")).to_have_count(1)
        page.locator("input").fill("zzz")
        expect(page.locator(".bars summary")).to_have_count(0)
        page.locator(".reset").click()
        expect(page.locator(".bars summary")).to_have_count(1)
    finally:
        page.context.set_offline(False)
