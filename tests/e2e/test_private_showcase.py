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
    expect(page.locator("form #id_username")).to_be_visible()
    assert f"/{language}/login/" in page.url
    expect(page.locator('a[href$="/register/"]')).to_have_count(0)
    expect(page.locator('a[href="/ru/privacy/"], a[href="/en/privacy/"]')).to_have_count(0)
    expect(page.locator(".app-header__nav")).to_have_count(0)
    page.locator("#id_username").fill(registered_user.email)
    page.locator("#id_password").fill("e2e-password-12345")
    page.locator('form button[type="submit"].button--primary').click()
    expect(page).to_have_url(requested)
    expect(page.locator(".app-header__nav")).to_be_visible()
