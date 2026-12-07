"""Возврат на запрошенную страницу закрытой витрины после входа."""

from typing import Any

import pytest
from playwright.sync_api import Page, expect

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


@pytest.mark.parametrize("language", ["ru", "en"])
def test_closed_showcase_login(
    page: Page, live_server: Any, registered_user: Any, settings: Any, language: str
) -> None:
    settings.PRIVATE_SHOWCASE = True
    requested = f"{live_server.url}/{language}/privacy/"
    page.goto(requested)
    expect(page.locator("main h1")).to_be_visible()
    expect(page.locator("form #id_username")).to_be_visible()
    assert f"/{language}/login/" in page.url
    expect(page.locator("#breadcrumbs, .app-header__login, .auth-layout__intro")).to_have_count(0)
    expect(page.locator(f'a[href="/{language}/password/reset/"]')).to_be_visible()
    expect(page.locator('a[href$="/register/"]')).to_have_count(0)
    expect(page.locator('a[href="/ru/privacy/"], a[href="/en/privacy/"]')).to_have_count(0)
    expect(page.locator(".app-header__nav")).to_have_count(0)
    page.set_viewport_size({"width": 390, "height": 844})
    expect(page.locator(".auth-card")).to_be_in_viewport(ratio=1)
    page.locator("#id_username").fill(registered_user.email)
    page.locator("#id_password").fill("e2e-password-12345")
    page.locator('form button[type="submit"].button--primary').click()
    expect(page).to_have_url(requested)
    expect(page.locator(".app-header__burger")).to_be_visible()
    page.set_viewport_size({"width": 700, "height": 900})
    expect(page.locator(".app-header__nav")).to_be_visible()
    expect(page.locator(".app-header__burger")).to_be_hidden()
    assert page.locator(".main-nav__label").evaluate_all(
        "labels => labels.every(label => label.scrollWidth <= label.clientWidth + 2)"
    )
    assert page.locator(".app-header__nav").evaluate(
        """nav => nav.getBoundingClientRect().top >=
            document.querySelector('.app-header__actions').getBoundingClientRect().bottom"""
    )
    expect(page.locator(".app-header__actions .palette-trigger")).to_be_visible()
    page.locator(".app-header__nav button[popovertarget]").first.click()
    expect(page.locator(".main-nav__dropdown:popover-open")).to_be_visible()
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": 1280, "height": 800})
    expect(page.locator(".app-header__nav")).to_be_visible()
