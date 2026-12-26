"""
Сквозные сценарии кабинета: вход с кодом, восстановление пароля и смена почты по ссылке
из письма, «Мой регион», пометки, обращения и удаление учётной записи.
"""

from __future__ import annotations

import re
from typing import Any

import pytest
from django.core.cache import cache
from playwright.sync_api import Page, expect

from apps.accounts import totp

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

PASSWORD = "e2e-password-12345"


@pytest.mark.parametrize("route", ["login", "register"])
def test_study_follows_theme_and_keeps_form_first_on_phone(
    page: Page, site: Any, route: str
) -> None:
    """Рисунок виден при явной теме и на телефоне располагается под формой."""
    page.emulate_media(color_scheme="light")
    page.add_init_script('localStorage.setItem("regionlens:theme", "dark")')
    page.set_viewport_size({"width": 1366, "height": 900})
    page.goto(f"{site.url}/ru/{route}/")
    study = page.locator(".auth-layout__aside img")
    expect(study).to_have_attribute("src", re.compile(r"/study\.svg#night-mode$"))
    expect(study).to_be_visible()
    page.locator(".theme-menu__trigger").click()
    page.locator(".theme-menu [data-theme-choice=light]").click()
    expect(study).to_have_attribute("src", re.compile(r"/study\.svg#day-mode$"))
    page.set_viewport_size({"width": 390, "height": 844})
    expect(study).to_be_visible()
    assert study.evaluate(
        """async img => {
            await img.decode();
            return img.getBoundingClientRect().top >=
                document.querySelector(".auth-card").getBoundingClientRect().bottom;
        }"""
    )


@pytest.fixture(autouse=True)
def fresh_counters() -> None:
    """Пределы частоты считаются в кэше процесса; сценарии не должны их делить."""
    cache.clear()


def sign_in(page: Page, site: Any, email: str, password: str = PASSWORD) -> None:
    """Войти паролем."""
    page.goto(f"{site.url}/ru/login/")
    page.fill("input[name='username']", email)
    page.fill("input[name='password']", password)
    page.locator("main button[type='submit']").click()
    page.wait_for_load_state("networkidle")


def link_from(message: Any, fragment: str) -> str:
    """Адрес из письма, содержащий ``fragment``."""
    found = re.search(rf"https?://\S*{re.escape(fragment)}\S*", message.body)
    assert found, message.body
    return found.group(0)


class TestSignIn:
    """Вход и первая страница кабинета."""

    def test_login_opens_overview(self, page: Page, site: Any, registered_user: Any) -> None:
        """После входа — обзор кабинета с четырьмя вкладками."""
        sign_in(page, site, registered_user.email)
        assert page.url.endswith("/ru/cabinet/")
        expect(page.locator(".cabinet-tabs__tab")).to_have_count(4)
        expect(page.locator(".cabinet-tabs__tab[aria-current='page']")).to_have_text(
            re.compile("Обзор")
        )

    def test_two_factor_is_enabled_and_asked(
        self, page: Page, site: Any, registered_user: Any
    ) -> None:
        """Вход с кодом: включение по QR-ключу, резервные коды, затем код при входе."""
        sign_in(page, site, registered_user.email)
        page.goto(f"{site.url}/ru/cabinet/security/")
        page.get_by_role("link", name="Включить вход с кодом").click()
        expect(page.locator(".qr-code__image")).to_be_visible()

        secret = page.locator(".qr-code__secret").inner_text().replace(" ", "")
        step = totp.current_step()
        page.fill("input[name='code']", totp.code_at(secret, step))
        page.locator("main button[type='submit']").click()
        expect(page.locator(".recovery-codes li")).to_have_count(totp.RECOVERY_COUNT)

        page.locator(".user-menu__trigger").click()
        page.locator(".user-menu__form button").click()
        page.wait_for_load_state("networkidle")

        sign_in(page, site, registered_user.email)
        assert "/login/code/" in page.url
        # Код включения уже принят: следующий шаг — в пределах допуска часов.
        page.fill("input[name='code']", totp.code_at(secret, step + 1))
        # Рядом с формой кода — скрытая форма продления срока: отправить именно код.
        page.locator("main form:has(input[name='code']) button[type='submit']").click()
        page.wait_for_url("**/ru/cabinet/", wait_until="networkidle")
        assert page.url.endswith("/ru/cabinet/")


def test_region_picker(
    page: Page, site: Any, registered_user: Any, warehouse_committed: Any
) -> None:
    """Выбор с клавиатуры, возврат к сохранённому региону и сброс в профиле."""
    from tests.e2e.conftest import open_session

    open_session(page.context, site, registered_user)
    page.goto(f"{site.url}/ru/cabinet/")
    panel = page.locator("[data-region-picker]")
    field = panel.locator("input[type=search]")
    expect(panel.locator(".combobox__trigger")).to_be_visible()
    page.locator(".region-pick button[type=submit]").click()
    expect(field).to_be_focused()
    field.fill("яяяяя")
    field.press("Enter")
    expect(panel.locator(".combobox__empty")).to_be_visible()
    field.fill("татар")
    field.press("Enter")
    expect(panel.locator("select")).to_have_value("RU-TA")
    page.locator(".region-pick button[type=submit]").click()
    expect(page.locator(".region-band__title")).to_contain_text("Татарстан")
    page.goto(f"{site.url}/ru/cabinet/settings/")
    trigger = panel.locator(".combobox__trigger")
    expect(trigger).to_contain_text("Татарстан")
    trigger.click()
    field.press("Escape")
    expect(trigger).to_be_focused()
    trigger.click()
    panel.locator('[role="option"][data-value=""]').click()
    page.locator('form[action$="/profile/"] button[type=submit]').click()
    page.wait_for_url("**/settings/#settings-profile")
    page.goto(f"{site.url}/ru/cabinet/")
    expect(panel.locator("select")).to_have_value("")


class TestLinksFromMail:
    """Сценарии со ссылкой из письма."""

    def test_password_reset(
        self, page: Page, site: Any, registered_user: Any, mailoutbox: list[Any]
    ) -> None:
        """Ссылка восстановления назначает новый пароль, с ним можно войти."""
        page.goto(f"{site.url}/ru/password/reset/")
        page.fill("input[name='email']", registered_user.email)
        page.locator("main button[type='submit']").click()
        expect(page).to_have_url(f"{site.url}/ru/password/reset/sent/")

        page.goto(link_from(mailoutbox[-1], "/password/reset/"))
        expect(page).to_have_url(re.compile(r"/password/reset/[^/]+/set-password/$"))
        page.fill("input[name='new_password1']", "Новый-Пароль-Для-Входа-2026")
        page.fill("input[name='new_password2']", "Новый-Пароль-Для-Входа-2026")
        page.locator("main button[type='submit']").click()
        expect(page).to_have_url(f"{site.url}/ru/password/reset/done/")

        sign_in(page, site, registered_user.email, "Новый-Пароль-Для-Входа-2026")
        expect(page).to_have_url(f"{site.url}/ru/cabinet/")

    def test_email_change(
        self, page: Page, site: Any, registered_user: Any, mailoutbox: list[Any]
    ) -> None:
        """Новый адрес — после кнопки на странице из письма; прежний получает уведомление."""
        sign_in(page, site, registered_user.email)
        page.goto(f"{site.url}/ru/cabinet/security/")
        page.locator("summary", has_text="Сменить адрес").click()
        page.fill("input[name='new_email']", "renamed@example.com")
        page.locator("form[action$='/security/email/'] input[name='password']").fill(PASSWORD)
        page.get_by_role("button", name="Отправить ссылку на новый адрес").click()
        expect(page.get_by_text("Ждёт подтверждения")).to_be_visible()
        assert mailoutbox[-1].to == ["renamed@example.com"]

        page.goto(link_from(mailoutbox[-1], "/email/confirm/"))
        page.get_by_role("button", name="Подтвердить адрес").click()
        page.wait_for_load_state("networkidle")
        expect(page.locator(".cabinet-block__lead").first).to_have_text("renamed@example.com")
        assert mailoutbox[-1].to == [registered_user.email]


class TestMyRegion:
    """«Это мой регион» у гостя."""

    def test_guest_chooses_region(self, page: Page, site: Any, warehouse_committed: Any) -> None:
        """Кнопка в паспорте нажимается без перезагрузки; главная и шапка — с регионом."""
        from apps.catalog.models import Territory

        territory = Territory.objects.comparable().first()
        page.goto(f"{site.url}/ru/regions/{territory.slug}/")
        button = page.locator(".my-region-form button")
        expect(button).to_have_attribute("aria-pressed", "false")
        button.click()
        expect(page.locator(".my-region-form button")).to_have_attribute("aria-pressed", "true")

        page.goto(f"{site.url}/ru/")
        expect(page.locator(".region-band__title")).to_have_text(territory.name)
        expect(page.locator(".app-header__region")).to_be_visible()


class TestCabinetSections:
    """Пометки, обращения, удаление."""

    def test_note_on_saved_region(self, page: Page, site: Any, registered_user: Any) -> None:
        """Пометка к отметке правится на месте и остаётся после обновления страницы."""
        from apps.catalog.models import Territory
        from apps.workspace.models import Favorite

        Favorite.objects.create(
            user=registered_user, territory=Territory.objects.comparable().first()
        )
        sign_in(page, site, registered_user.email)
        page.goto(f"{site.url}/ru/cabinet/saved/")
        page.locator(".tile__note").click()
        field = page.locator(".tile input.inplace__field")
        field.fill("сравнить с соседями")
        field.press("Enter")
        expect(page.locator(".tile__note")).to_have_text("сравнить с соседями")
        page.wait_for_load_state("networkidle")
        page.reload()
        expect(page.locator(".tile__note")).to_have_text("сравнить с соседями")

    def test_view_saved_from_menu_and_undone(
        self, page: Page, site: Any, registered_user: Any, warehouse_committed: Any
    ) -> None:
        """«В Сохранённое» в меню — одним нажатием; в «Сохранённом» вид убирается и возвращается."""
        sign_in(page, site, registered_user.email)
        page.goto(f"{site.url}/ru/rankings/")
        page.wait_for_load_state("networkidle")
        page.locator("button[popovertarget=save-menu]").click()
        page.locator("#save-menu button", has_text="В Сохранённое").click()
        expect(page.locator("button[popovertarget=save-menu]")).to_contain_text("Сохранено")

        page.goto(f"{site.url}/ru/cabinet/saved/")
        expect(page.locator(".tile")).to_have_count(1)
        page.locator(".tile__remove").click()
        expect(page.locator(".tile")).to_have_count(0)
        page.locator(".saved-undo button").click()
        expect(page.locator(".tile")).to_have_count(1)

    def test_ticket_appears_in_cabinet(self, page: Page, site: Any, registered_user: Any) -> None:
        """Обращение из учётной записи видно в кабинете."""
        sign_in(page, site, registered_user.email)
        page.goto(f"{site.url}/ru/feedback/")
        page.fill("input[name='subject']", "Вопрос о постоянном составе")
        page.fill("textarea[name='body']", "Почему в неравенстве по умолчанию не все субъекты?")
        page.check("input[name='consent']")
        page.get_by_role("button", name="Отправить обращение").click()
        page.get_by_role("link", name="Обращение в кабинете").click()
        expect(page.locator(".cabinet__heading")).to_have_text("Вопрос о постоянном составе")

        page.goto(f"{site.url}/ru/cabinet/tickets/")
        expect(page.locator(".ticket-row")).to_have_count(1)

    def test_recent_pages_do_not_show_private_titles_after_logout(
        self, page: Page, site: Any, registered_user: Any
    ) -> None:
        """Общая история хранит публичные страницы и очищает прежние личные записи."""
        from apps.feedback.models import Ticket

        ticket = Ticket.objects.create(
            author=registered_user,
            subject="Личное обращение для проверки",
            contact_name=registered_user.full_name,
            contact_email=registered_user.email,
        )
        sign_in(page, site, registered_user.email)
        page.goto(f"{site.url}/ru/regions/")
        page.evaluate("""() => localStorage.setItem('regionlens:recent', JSON.stringify(
            [{title:'Прежняя личная запись',url:'/ru/cabinet/',lang:'ru'}]
        ))""")
        page.goto(site.url + ticket.cabinet_url)
        expect(page).to_have_title(re.compile(ticket.subject))
        page.locator(".user-menu__trigger").click()
        page.locator(".user-menu__form button").click()
        expect(page.locator(".app-header__login")).to_be_visible()
        page.goto(f"{site.url}/ru/about/")
        page.locator(".palette-trigger").click()
        results = page.locator("#palette-results")
        expect(results).to_contain_text("Регионы")
        expect(results).not_to_contain_text(ticket.subject)
        expect(results).not_to_contain_text("Прежняя личная запись")

    def test_account_is_deleted(
        self, page: Page, site: Any, registered_user: Any, mailoutbox: list[Any]
    ) -> None:
        """Удаление учётной записи паролем: выход, письмо, вход больше не работает."""
        sign_in(page, site, registered_user.email)
        page.goto(f"{site.url}/ru/cabinet/data/")
        page.locator("summary", has_text="Удалить учётную запись").click()
        page.locator("form[action$='/cabinet/data/'] input[name='password']").fill(PASSWORD)
        page.check("input[name='confirm']")
        page.get_by_role("button", name="Удалить", exact=True).click()
        page.wait_for_load_state("networkidle")
        expect(page.locator(".app-header__login")).to_be_visible()
        assert mailoutbox[-1].to == [registered_user.email]

        sign_in(page, site, registered_user.email)
        assert "/login/" in page.url
