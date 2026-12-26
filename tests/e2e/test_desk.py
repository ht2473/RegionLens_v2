"""Ввод таблицы из буфера и перетаскивание файлов на рабочий стол."""

from typing import Any

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import open_session

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def test_table_examples(page: Page, site: Any, registered_user: Any) -> None:
    """Примеры в справке помещаются в карточки при смене ширины страницы."""
    open_session(page.context, site, registered_user)
    for locale in ("ru", "en"):
        page.goto(f"{site.url}/{locale}/own-data/")
        page.locator(".desk-help__item summary").first.click()
        tables = page.locator(".table-forms table")
        expect(tables).to_have_count(4)
        page.evaluate("document.fonts.ready")
        for width, columns in ((320, 1), (768, 2), (1480, 4)):
            page.set_viewport_size({"width": width, "height": 864})
            assert tables.evaluate_all(
                """(tables, columns) => {
                    const rows = new Set(tables.map(t => t.parentElement.offsetTop));
                    return rows.size * columns === tables.length && tables.every(t =>
                        t.offsetWidth <= t.parentElement.clientWidth &&
                        t.scrollWidth <= t.clientWidth &&
                        t.caption?.textContent.trim());
                }""",
                columns,
            )


def test_edit_after_paste(page: Page, site: Any, registered_user: Any) -> None:
    """Разметка нужна только для исходной целой таблицы из буфера."""
    open_session(page.context, site, registered_user)
    page.goto(f"{site.url}/ru/own-data/new/")
    field = page.locator("textarea[data-paste-ready]")
    markup = page.locator('input[name="markup"]')
    field.evaluate("""el => {
        const data = new DataTransfer();
        data.setData("text/html", "<table><tr><td>12</td></tr></table>");
        el.dispatchEvent(new ClipboardEvent("paste", {clipboardData: data}));
        el.value = "12";
        el.dispatchEvent(new InputEvent("input", {inputType:"insertFromPaste"}));
    }""")
    assert "12" in markup.input_value()
    field.fill("23")
    assert markup.input_value() == ""


def test_many_files_are_not_silently_truncated(
    page: Page, site: Any, registered_user: Any, settings: Any
) -> None:
    """Несколько файлов на странице не отправляются как один."""
    open_session(page.context, site, registered_user)
    settings.USERDATA_UPLOAD_MAX_BYTES = 4
    page.goto(f"{site.url}/ru/own-data/")
    zone = page.locator("[data-drop-ready]")
    zone.evaluate("""el => {
        const data = new DataTransfer();
        for (const name of ["a.csv", "b.csv"]) data.items.add(new File(["123"], name));
        el.dispatchEvent(new DragEvent("drop", {dataTransfer: data, bubbles: true}));
    }""")
    expect(page.locator("[data-size-error]")).to_contain_text("один файл", timeout=2500)
    expect(zone.locator("input")).to_have_attribute("aria-invalid", "true")
    zone.locator("input").set_input_files(
        {"name": "big.csv", "mimeType": "text/csv", "buffer": b"12345"}
    )
    expect(page.locator("[data-size-error]")).to_be_visible()
    expect(page.locator("[data-size-error]")).to_contain_text("Файл больше")
