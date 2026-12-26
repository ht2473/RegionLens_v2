"""Справка, проверка выгрузки и обращение из открытой страницы."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs

import pytest
from django.conf import settings
from django.test import Client
from playwright.sync_api import Page, expect

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def test_file_check(page: Page, site: Any) -> None:
    """Лишний символ не отбрасывается, файл и его имя остаются в браузере."""
    page.goto(site.url + "/ru/verify/")
    form = page.locator("[data-file-check]")
    expect(form.locator("[data-picker]")).to_be_visible()
    form.locator("summary").click()
    field = form.locator("input[name=sha256]")
    submit = form.locator("button")
    field.fill("1" * 65)
    expect(submit).to_be_disabled()
    expect(field).to_have_attribute("aria-invalid", "true")
    field.fill("1" * 64)
    expect(submit).to_be_enabled()
    page.locator("#file").set_input_files(
        {"name": "report.txt", "mimeType": "text/plain", "buffer": b"sample report"}
    )
    expect(form.locator("[data-file-title]")).to_have_text("report.txt")
    expect(submit).to_be_enabled()
    digest = field.input_value()
    assert len(digest) == 64 and digest != "1" * 64
    with page.expect_request(lambda r: r.method == "POST") as sent:
        submit.click()
    data = parse_qs(sent.value.post_data or "")
    assert set(data) == {"csrfmiddlewaretoken", "sha256"}
    assert data["sha256"] == [digest]
    expect(page.locator(".file-check__result")).to_be_visible()


def test_feedback_correction(page: Page, site: Any, admin_panel_client: Client) -> None:
    """Гость исправляет ошибку и получает квитанцию со своей темой."""
    page.goto(site.url + "/ru/about/")
    page.locator('main a[href="/ru/feedback/"]').first.click()
    page.locator("#id_contact_name").fill("Тестовый пользователь")
    page.locator("#id_contact_email").fill("user@example.com")
    page.locator("#id_subject").fill("Вопрос о населении")
    page.locator("#id_body").fill("Вопрос")
    page.locator("#id_consent").check()
    submit = page.locator("main button[type=submit]")
    submit.click()
    summary = page.locator("[data-error-summary]")
    expect(summary).to_be_focused()
    expect(page.locator("[name=page_url]")).to_have_value("/ru/about/")
    summary.locator("a").click()
    expect(page.locator("#id_body")).to_be_focused()
    page.locator("#id_body").fill("Какой год последний в статистике населения?")
    submit.click()
    expect(page.locator(".feedback-receipt")).to_contain_text("Вопрос о населении")
    page.reload()
    expect(page.locator(".feedback-receipt")).to_contain_text("Вопрос о населении")

    name = settings.SESSION_COOKIE_NAME
    page.context.add_cookies(
        [{"name": name, "value": admin_panel_client.cookies[name].value, "url": site.url}]
    )
    page.goto(site.url + "/ru/manage/tickets/?q=нетсовпадений")
    reset = page.locator("main .empty-state a")
    expect(reset).to_have_text("Показать все обращения")
    reset.click()
    expect(page.locator("main #q")).to_have_value("")
    page.locator(".admin-table a", has_text="Вопрос о населении").click()
    expect(page.locator('main a[href="/ru/about/"]')).to_have_text("/ru/about/")


def test_mobile_contents(page: Page, site: Any) -> None:
    """Выбранный на телефоне раздел виден целиком под закреплённой шапкой."""
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(site.url + "/ru/terms/")
    page.locator("main select.toc-pills__picker").select_option("#own-data")
    expect(page.locator("#terms-own-data")).to_be_in_viewport(ratio=1)
    page.wait_for_function(
        """() => {
            const h = document.querySelector('#terms-own-data');
            const r = h.getBoundingClientRect();
            return h.contains(document.elementFromPoint(r.left + 5, r.top + 5));
        }"""
    )
