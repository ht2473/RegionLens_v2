"""
Свои данные целиком в браузере, после входа: выбор файла → сразу «Проверка» (одна таблица
и вопросов нет — шаги «Файл» и «Что в таблице» проходятся сами) → исследование с первыми
карточками → карта на холсте → страница таблицы; на 1440 и 390 точках, по-английски;
разметка каждого шага, и пропущенных, — под аудитом доступности и размера целей нажатия.
"""

from __future__ import annotations

import re
import shutil
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from django.urls import reverse
from playwright.sync_api import BrowserContext, Locator, Page, Route, expect

from apps.userdata.models import Study
from tests.e2e.conftest import open_session
from tests.e2e.test_accessibility import AUDIT_SCRIPT, TARGET_SCRIPT
from tests.e2e.test_responsive import OVERFLOW_SCRIPT

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "userdata" / "environment.csv"
TITLE = "Население в городах с высоким"


@pytest.fixture
def own_data(settings: Any, tmp_path: Path, warehouse_committed: Path, site: Any) -> Iterator[Any]:
    """Каталог таблиц на время сценария; сервер — с собранным складом."""
    settings.USERDATA_DIR = tmp_path / "userdata"
    yield site
    shutil.rmtree(settings.USERDATA_DIR, ignore_errors=True)


def _walk(page: Page, base: str, language: str = "ru") -> list[str]:
    """Пройти мастер; вернуть нарушения разметки по шагам."""
    problems: list[str] = []

    def audit() -> None:
        page.evaluate("async () => { await document.fonts.ready; }")
        # Графики добавляют текстовую замену после подключения своего модуля.
        expect(page.locator("p.visually-hidden + rl-chart")).to_have_count(
            page.locator("rl-chart").count()
        )
        problems.extend(f"{page.url}: {item}" for item in page.evaluate(AUDIT_SCRIPT))
        problems.extend(f"{page.url}: {item}" for item in page.evaluate(TARGET_SCRIPT))
        overflow = page.evaluate(OVERFLOW_SCRIPT)
        if overflow["overflow"] > 0:
            problems.append(f"{page.url}: переполнение {overflow}")

    page.goto(f"{base}/{language}/own-data/new/")
    audit()
    # Выбранный файл уходит сам; одна таблица без вопросов — сразу проверка.
    page.locator('[data-file-drop][data-drop-ready="true"] input[type=file]').set_input_files(
        str(FIXTURE)
    )
    page.wait_for_url("**/series/")
    expect(page.locator(".series-form")).to_be_visible()
    audit()
    review = page.url
    for step in ("file", "table"):
        page.goto(review.replace("/series/", f"/{step}/"))
        audit()
    page.goto(review)
    page.locator(".series-form button.button--primary[type=submit]").click()
    page.wait_for_url("**/own-data/studies/**")
    expect(page.locator(".study-card .geo-map, .study-card .tile-map")).to_have_count(1)
    expect(page.locator(".study-card")).to_have_count(5)
    # Карточки приходят отдельными запросами. Карта может появиться раньше графика.
    expect(page.locator(".study-card__slot .study-card__waiting")).to_have_count(0)
    expect(page.locator('rl-chart[data-options$="-timeline"]')).to_have_count(1)
    audit()
    _calc_dialog(page)
    audit()
    page.keyboard.press("Escape")
    return problems


def _calc_dialog(page: Page) -> None:
    """
    Окно «Расчёт показателя» в исследовании перестраивается от выбора расчёта сразу, без
    «Проверить»: своя формула — поле формулы, плитка — описание метода.
    """
    page.locator("[data-dialog-open=calc-dialog]").first.click()
    dialog = page.locator("#calc-dialog")
    dialog.locator("#calc-form").wait_for()
    dialog.locator("label.calc-pill:has(#calc-op-free)").click()
    expect(dialog.locator("#calc-expression")).to_be_visible()
    dialog.locator(".calc-tile").first.click()
    expect(dialog.locator(".calc-panel__method")).to_be_visible()
    expect(dialog.locator("#calc-expression")).to_have_count(0)


def _open_card(page: Page) -> None:
    """Карточка карты в исследовании → та же карта на холсте."""
    page.locator(".study-card__open").first.click()
    page.wait_for_url("**/map/**")
    page.wait_for_load_state("networkidle")


def test_upload_selected_before_script_loads(
    page: Page, own_data: Any, registered_user: Any
) -> None:
    """Выбранный до загрузки сценария файл можно отправить вручную."""
    open_session(page.context, own_data, registered_user)
    paused: list[Route] = []
    module = "**/js/ui/upload.js"

    def hold_module(route: Route) -> None:
        paused.append(route)

    page.route(module, hold_module)
    with page.expect_request(module):
        page.goto(f"{own_data.url}/ru/own-data/new/", wait_until="domcontentloaded")
    page.locator("[data-file-drop] input[type=file]").set_input_files(str(FIXTURE))
    assert len(paused) == 1
    paused[0].continue_()
    expect(page.locator("[data-file-name]")).to_have_text(FIXTURE.name)
    page.locator("[data-file-drop-fallback] button").click()
    expect(page.locator(".series-form")).to_be_visible()


def test_journey_desktop(page: Page, own_data: Any, registered_user: Any) -> None:
    open_session(page.context, own_data, registered_user)
    page.set_viewport_size({"width": 1440, "height": 900})
    problems = _walk(page, own_data.url)
    expect(page.locator(".study-card__title").first).to_contain_text(TITLE)
    expect(page.locator(".study-page .own-private")).to_contain_text("видно только вам")
    grip = page.locator(".study-card [data-grip]").first
    expect(grip).to_be_visible()
    expect(grip).to_have_css("opacity", "1")
    for mode in ("reduce", "no-preference"):
        page.emulate_media(reduced_motion=mode)
        duration = page.locator("#study-cards").evaluate("""async field => {
            await new Promise(requestAnimationFrame);
            await new Promise(requestAnimationFrame);
            return window.Sortable.get(field).option("animation");
        }""")
        assert (duration == 0) == (mode == "reduce")
    card = page.locator(".study-card").filter(has=page.locator("[data-geo-map]"))
    card.locator(".card-settings__toggle").click()
    settings = card.locator("[data-card-settings]")
    settings.locator('[name="marks"][value="symbols"]').check()
    expect(settings.locator("[data-map-scale-settings]")).to_be_hidden()
    expect(settings.locator("[data-card-draft]")).to_be_visible()
    settings.locator("[data-card-reset]").click()
    expect(settings.locator("[data-card-draft]")).to_be_hidden()
    expect(settings.locator("[data-map-scale-settings]")).to_be_visible()
    settings.locator('[name="marks"][value="symbols"]').check()
    apply = settings.get_by_role("button", name="Применить к карточке")
    edit = settings.get_attribute("action")
    assert edit is not None
    page.route(f"**{edit}", lambda route: route.fulfill(status=503))
    apply.click()
    expect(settings.locator("[data-card-error]")).to_have_text("Сохранение не подтверждено")
    expect(apply).to_be_enabled()
    page.unroute(f"**{edit}")
    refresh = card.locator(".study-card__slot").get_attribute("hx-get")
    assert refresh is not None
    with page.expect_response(f"**{refresh}") as updated:
        apply.click()
        expect(page.locator("[data-study-status]")).to_have_text("Сохранено")
    assert updated.value.ok
    expect(card.locator("[data-card-feedback]")).to_have_text("Карточка обновлена")
    expect(card.locator(".geo-map__symbol").first).to_be_visible()

    _inspect_study_map(page, card)
    _open_card(page)
    expect(page.locator(".surface-head__private")).to_have_text("видно только вам")
    page.locator(".surface-head__about a").click()
    # Ссылка ведёт к ряду в «Обзоре» таблицы: он выбран, рядом — переход в исследование.
    page.wait_for_url(re.compile(r"/own-data/[^/]+/\?show="))
    problems.extend(page.evaluate(AUDIT_SCRIPT))
    expect(page.locator(".dataset-detail__actions").first).to_be_visible()
    expect(page.locator("#dataset-checks")).to_be_attached()
    assert not problems, "\n".join(problems)


def _inspect_study_map(page: Page, card: Locator) -> None:
    """Выбрать регион с клавиатуры, снять выделение двумя способами и закрыть карту."""
    opener = card.locator("[data-map-open]")
    opener.click()
    viewer = card.locator(".map-viewer")
    expect(viewer).to_be_visible()
    assert viewer.locator(".map-viewer__scroll").evaluate(
        "e => e.scrollHeight - e.clientHeight <= 1 && e.scrollWidth - e.clientWidth <= 1"
    )
    viewer.locator("[data-map-area]").select_option("0")
    moscow = viewer.locator('.geo-map__inset a[data-region="RU-MOW"][tabindex="0"]')
    url = page.url
    moscow.focus()
    moscow.press("Space")
    expect(page).to_have_url(url)
    expect(moscow).to_have_attribute("aria-pressed", "true")
    expect(viewer.locator(".map-regions__value")).to_contain_text("Москва")
    expect(viewer.locator("[data-map-passport]")).to_have_attribute("href", "/ru/regions/moskva/")
    moscow.press("Space")
    expect(moscow).to_have_attribute("aria-pressed", "false")
    expect(viewer.locator("[data-map-clear]")).to_be_hidden()
    moscow.press("Space")
    viewer.locator("[data-map-clear]").click()
    expect(moscow).to_have_attribute("aria-pressed", "false")
    expect(viewer.locator(".map-regions__value")).to_be_empty()
    expect(viewer.locator("[data-map-passport]")).to_be_hidden()
    symbol = viewer.locator('.geo-map__symbol[data-territory="RU-MOW"]')
    expect(symbol).to_have_css("cursor", "pointer")
    symbol.click()
    expect(moscow).to_have_attribute("aria-pressed", "true")
    expect(viewer.locator(".map-regions__value")).to_contain_text("Москва")
    viewer.get_by_role("button", name="Закрыть", exact=True).click()
    expect(opener).to_be_focused()


def test_journey_phone(phone_context: BrowserContext, own_data: Any, registered_user: Any) -> None:
    open_session(phone_context, own_data, registered_user)
    page = phone_context.new_page()
    problems = _walk(page, own_data.url)
    expect(page.locator(".study-card__title").first).to_contain_text(TITLE)
    expect(page.locator(".study-card [data-grip]").first).to_be_visible()
    expect(page.locator("#study-toast")).to_be_hidden()
    actions = page.locator(".study-head__actions > *").evaluate_all(
        "buttons => buttons.map(button => button.getBoundingClientRect().top)"
    )
    assert actions[0] == actions[1] and actions[2] == actions[3] == actions[4]
    map_index = page.locator(".study-card [data-map-index]")
    map_index.locator("summary").tap()
    map_index.locator("[data-map-search]").fill("Москва")
    map_index.locator('[data-map-pick="RU-MOW"]').tap()
    expect(map_index.locator(".map-regions__value")).to_contain_text("Москва")
    map_index.locator("[data-map-clear]").tap()
    expect(map_index.locator(".map-regions__value")).to_be_empty()
    assert not problems, "\n".join(problems)
    _open_card(page)
    page.locator(".surface-head__about a").click()
    page.wait_for_url(re.compile(r"/own-data/[^/]+/\?show="))
    coverage = page.locator("rl-coverage")
    expect(coverage).to_be_visible()
    expect(page.locator(".quality-matrix")).to_be_hidden()
    coverage.locator("#coverage-year").select_option(index=0)
    counts = coverage.locator("[data-coverage-count]").all_text_contents()
    assert sum(map(int, counts)) == 85
    coverage.locator("summary").tap()
    coverage.locator("#coverage-region").fill("Москва")
    expect(coverage.locator("[data-coverage-regions] li").first).to_contain_text("Москва")
    chosen_url = page.url
    expect(page.locator("#dataset-detail")).to_be_visible()
    page.get_by_role("link", name="Все показатели", exact=True).tap()
    page.wait_for_url("**#dataset-browser")
    assert "?show=" not in page.url
    expect(page.locator("#dataset-detail")).not_to_be_visible()
    first = page.locator("[data-dataset-pick]").first
    expect(first).to_be_visible()
    first.tap()
    page.wait_for_url(re.compile(r"/own-data/[^/]+/\?show="))
    expect(page.locator("#dataset-detail")).to_be_visible()
    expect(first).to_have_attribute("aria-current", "true")
    page.go_back()
    page.wait_for_url("**#dataset-browser")
    expect(first).to_be_visible()
    page.go_back()
    expect(page).to_have_url(chosen_url)
    expect(page.locator("#dataset-detail")).to_be_visible()


def test_study_save_phone(
    phone_context: BrowserContext, own_data: Any, registered_user: Any
) -> None:
    """Быстрые правки идут по порядку, переадресация не выдаётся за запись."""
    study = Study.objects.create(owner=registered_user, title="Исследование")
    open_session(phone_context, own_data, registered_user)
    page = phone_context.new_page()
    path = reverse("userdata:study", args=[study.public_id])
    page.goto(f"{own_data.url}{path}")
    title = page.locator("[data-inplace=study-title]")
    status = page.locator("[data-study-status]")
    edit_url = page.locator("[data-study]").get_attribute("data-study")
    assert edit_url is not None
    edit = f"**{edit_url}"
    intercepted: list[Route] = []

    def hold_first(route: Route) -> None:
        intercepted.append(route)
        if len(intercepted) > 1:
            route.continue_()

    def rename(name: str) -> None:
        title.tap()
        editor = page.locator(".inplace__field")
        editor.fill(name)
        editor.press("Enter")

    page.route(edit, hold_first)
    with page.expect_request(edit):
        rename("Первая правка")
    rename("Вторая правка")
    expect(status).to_have_text("Сохраняем…")
    assert len(intercepted) == 1
    intercepted[0].continue_()
    expect(status).to_have_text("Сохранено")
    expect(page.locator("#breadcrumbs .breadcrumbs__current")).to_have_text("Вторая правка")
    expect(page.locator("#study-title")).to_have_value("Вторая правка")
    expect(title).to_have_accessible_name(re.compile("Вторая правка"))
    expect(page).to_have_title(re.compile("^Вторая правка — "))
    study.refresh_from_db()
    assert study.title == "Вторая правка"
    page.unroute(edit, hold_first)

    def without_script_header(route: Route) -> None:
        # Сам сервер возвращает 302 после сохранения без X-Study; браузер не может его подтвердить.
        headers = route.request.headers
        del headers["x-study"]
        route.continue_(headers=headers)

    page.route(edit, without_script_header)
    rename("Правка с переадресацией")
    expect(status).to_have_text("Сохранение не подтверждено")
    expect(page.locator("#breadcrumbs .breadcrumbs__current")).to_have_text("Вторая правка")
    page.unroute(edit, without_script_header)

    page.route(edit, lambda route: route.abort())
    rename("Правка без соединения")
    expect(status).to_have_text("Сохранение не подтверждено")
    page.locator("[data-study-reload]").tap()
    expect(title).to_have_text("Правка с переадресацией")


@pytest.mark.parametrize("language", ["ru", "en"])
def test_phone_recovers_from_text_classes(
    phone_context: BrowserContext, own_data: Any, registered_user: Any, language: str
) -> None:
    open_session(phone_context, own_data, registered_user)
    page = phone_context.new_page()
    page.goto(f"{own_data.url}/{language}/own-data/new/")
    page.locator('[data-drop-ready="true"] input[type=file]').set_input_files(
        {
            "name": "classes.csv",
            "mimeType": "text/csv",
            "buffer": (
                "Регион;Класс\nМосква;А\nАмурская область;Б\n"
                "Самарская область;В\nМурманская область;Б\n"
            ).encode(),
        }
    )
    warning = "Регионы найдены" if language == "ru" else "Regions were found"
    expect(page.get_by_role("alert").filter(has_text=warning)).to_be_visible()
    page.locator('button[value="next"]').tap()
    expect(page.get_by_role("status").filter(has_text=warning)).to_be_visible()
    assert page.evaluate(OVERFLOW_SCRIPT)["overflow"] == 0
    page.locator('a.button[href$="/table/"]').tap()
    expect(page.get_by_role("alert").filter(has_text=warning)).to_be_visible()
    page.locator('a.button[href$="/file/"]').tap()
    page.locator('a.button[href$="/new/"]').tap()
    page.locator('[data-drop-ready="true"] input[type=file]').set_input_files(str(FIXTURE))
    expect(page.locator(".series-form")).to_be_visible()


def test_journey_english(page: Page, own_data: Any, registered_user: Any) -> None:
    open_session(page.context, own_data, registered_user)
    page.set_viewport_size({"width": 1440, "height": 900})
    problems = _walk(page, own_data.url, "en")
    _open_card(page)
    expect(page.locator(".surface-head__private")).to_have_text("visible only to you")
    assert page.locator("h1 [lang=ru]").count() == 1
    assert not problems, "\n".join(problems)


def _series_pick(page: Page) -> None:
    """
    Показатель в окне расчёта — перечнем с поиском внутри окна, а не выпадающим списком во
    весь экран; поиск отбирает на месте, Enter окно не пересчитывает и перечень не сворачивает.
    """
    pick = page.locator("#calc-a-pick")
    expect(pick.locator(".series-pick__title")).to_contain_text(TITLE)
    pick.locator("summary.series-pick__current").click()
    search = pick.locator("input[type=search]")
    search.fill("нет такого")
    expect(pick.locator(".series-pick__empty")).to_be_visible()
    search.fill("загрязн")
    expect(pick.locator("[data-filter-item]:not([hidden])").first).to_contain_text(TITLE)
    search.press("Enter")
    expect(pick).to_have_attribute("open", "")


def _analysis(page: Page, base: str) -> list[str]:
    """
    После сборки: страница таблицы с выбранным рядом, своя формула с показателем нажатием,
    предпросмотр и сохранение, «Связь с другими показателями», неравенство по ряду таблицы.
    """
    problems: list[str] = []

    def audit() -> None:
        page.wait_for_load_state("networkidle")
        problems.extend(f"{page.url}: {item}" for item in page.evaluate(AUDIT_SCRIPT))
        problems.extend(f"{page.url}: {item}" for item in page.evaluate(TARGET_SCRIPT))
        overflow = page.evaluate(OVERFLOW_SCRIPT)
        if overflow["overflow"] > 0:
            problems.append(f"{page.url}: переполнение {overflow}")

    _open_card(page)
    page.locator(".surface-head__about a").click()
    page.wait_for_url(re.compile(r"/own-data/[^/]+/"))
    audit()
    expect(page.locator(".dataset-detail__actions").first).to_be_visible()
    table_url = page.url.split("?")[0]
    page.locator("button[popovertarget=dataset-edit]").click()
    # Новый показатель — в окне «Расчёт показателя», как и в исследовании.
    page.locator("#dataset-edit a[href$='/calc/']").click()
    page.wait_for_url("**/calc/")
    audit()
    _series_pick(page)
    audit()
    page.locator("#calc-a-pick summary.series-pick__current").click()
    page.locator(".calc-pill", has_text="Своя формула").click()
    field = page.locator("#calc-expression")
    expect(field).to_be_visible()
    # Название показателя — из подсказки после «[».
    field.click()
    field.press_sequentially("[")
    page.locator("[data-calc-suggest] button", has_text=TITLE).first.click()
    expect(field).to_have_value(re.compile(r"^\[.+\]$"))
    field.press("End")
    field.press_sequentially(" * 2")
    page.fill("#calc-title", "Вдвое")
    page.locator("button[name=action][value=check]").click()
    # Предпросмотр: карта и сколько субъектов посчитано.
    expect(page.locator(".calc-preview__count")).to_be_visible()
    map_overflow = page.locator(".calc-preview .geo-map-wrapper").evaluate(
        "wrapper => wrapper.scrollWidth - wrapper.clientWidth"
    )
    assert map_overflow <= 1
    audit()
    page.locator("button[name=action][value=save]").click()
    page.wait_for_url(re.compile(r"/own-data/[^/]+/\?show="))
    page.goto(table_url + "related/")
    audit()
    expect(page.locator("h1")).to_be_visible()
    page.goto(table_url)
    key = page.locator("#dataset-views a").first.get_attribute("href") or ""
    page.goto(f"{base}/ru/analytics/inequality/?{key.split('?', 1)[1]}")
    audit()
    expect(page.locator(".tool-subject__title")).to_contain_text(TITLE)
    return problems


def test_analysis_desktop(page: Page, own_data: Any, registered_user: Any) -> None:
    open_session(page.context, own_data, registered_user)
    page.set_viewport_size({"width": 1440, "height": 900})
    problems = _walk(page, own_data.url)
    problems += _analysis(page, own_data.url)
    assert not problems, "\n".join(problems)


def test_analysis_phone(phone_context: BrowserContext, own_data: Any, registered_user: Any) -> None:
    open_session(phone_context, own_data, registered_user)
    page = phone_context.new_page()
    problems = _walk(page, own_data.url)
    problems += _analysis(page, own_data.url)
    assert not problems, "\n".join(problems)


def test_nested_choice_before_continuing(page: Page, own_data: Any, registered_user: Any) -> None:
    open_session(page.context, own_data, registered_user)
    page.goto(f"{own_data.url}/ru/own-data/new/")
    page.locator('[data-file-drop][data-drop-ready="true"] input[type=file]').set_input_files(
        str(FIXTURE.with_name("crime_wide.csv"))
    )
    page.wait_for_url("**/table/")
    groups = page.locator("fieldset:has(input[name^=nested-])")
    expect(groups).to_have_count(2)
    expect(groups.locator("input:checked")).to_have_count(0)
    submit = page.locator("button[name=action][value=next]")
    submit.click()
    expect(groups.first.locator("input:invalid").first).to_be_visible()
    groups.first.locator('input[value="none"]').check()
    groups.last.locator("input[type=radio]").nth(1).check()
    submit.click()
    page.wait_for_url("**/series/")
    expect(page.locator(".series-form")).to_be_visible()


def test_population_example(page: Page, own_data: Any, registered_user: Any) -> None:
    from django.test import Client

    from tests.support.userdata import built, version_of

    client = Client()
    client.force_login(registered_user)
    ds = built(client, kind="flow", per=("per100000",))
    record = version_of(ds).series.get(derived="per100000")
    open_session(page.context, own_data, registered_user)
    for lang, width, title in (
        ("ru", 1440, "Как получено значение на 100 000 жителей"),
        ("en", 390, "How the rate per 100,000 residents was calculated"),
    ):
        page.set_viewport_size({"width": width, "height": 900})
        page.goto(f"{own_data.url}/{lang}/own-data/{ds.public_id}/?show={record.code}")
        detail = page.locator("details").filter(has=page.get_by_text(title, exact=True))
        detail.locator("summary").click()
        expect(detail).to_contain_text("100 000 ≈")
        assert page.evaluate(OVERFLOW_SCRIPT)["overflow"] <= 0


def test_save_years_while_preview_is_pending(
    page: Page, own_data: Any, registered_user: Any
) -> None:
    """Запоздалый предпросмотр не должен отменять сохранение выбранных лет."""
    from django.test import Client

    from tests.support.userdata import built

    client = Client()
    client.force_login(registered_user)
    dataset = built(client)
    open_session(page.context, own_data, registered_user)
    url = reverse("userdata:dataset-calc", args=[dataset.public_id])
    page.goto(own_data.url + url)
    operation = page.locator("label:has(#calc-op-between)")
    if not operation.is_visible():
        page.locator("#calc-all summary").click()
    operation.click()
    last = page.locator("select[name=last]")
    expect(last).to_be_visible()
    years = sorted(last.locator("option").evaluate_all("xs => xs.map(x => x.value)"))
    assert len(years) > 2
    pending: list[Route] = []

    def hold_preview(route: Route) -> None:
        if "action=save" in (route.request.post_data or ""):
            route.continue_()
        else:
            pending.append(route)

    page.route("**" + url, hold_preview)
    with page.expect_request(
        lambda request: request.method == "POST" and request.url.endswith(url)
    ):
        last.select_option(years[-2])
    page.locator("button[value=save]").click()
    page.wait_for_url(re.compile(r"/own-data/[^/]+/\?show="))
    expect(page.locator("#dataset-detail")).to_contain_text(years[-2])
    assert pending


def test_interactive_study_file(
    phone_context: BrowserContext, own_data: Any, registered_user: Any, tmp_path: Path
) -> None:
    """После загрузки открывается автономный отчёт, исключённая заметка в нём отсутствует."""
    open_session(phone_context, own_data, registered_user)
    page = phone_context.new_page()
    assert not _walk(page, own_data.url)
    study = Study.objects.get(owner=registered_user)
    study.blocks.extend(
        [
            {"id": "publicnote", "kind": "text", "text": "Включённая заметка"},
            {"id": "hiddennote", "kind": "text", "text": "Скрытый текст", "report": False},
        ]
    )
    study.save(update_fields=["blocks"])
    page.reload()
    page.locator('[popovertarget="study-report"]').first.tap()
    with page.expect_download() as downloaded:
        page.locator('#study-report a[href*="format=html"]').tap()
    path = tmp_path / "study.html"
    downloaded.value.save_as(path)
    assert "Скрытый текст" not in path.read_text(encoding="utf-8")
    page.goto(path.as_uri())
    expect(page.locator("main")).to_contain_text("Включённая заметка")
    expect(page.locator(".bars summary").first).to_be_visible()
    menu = page.locator("nav select")
    captions = [text.partition(". ")[2] for text in menu.locator("option").all_text_contents()[1:]]
    assert len(set(captions)) > 1
    menu.select_option(index=2)
    expect(page.locator("article").nth(1)).to_be_focused()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("delay_chart", [False, True], ids=["immediate", "loading-chart"])
def test_word_with_pictures(
    page: Page, own_data: Any, registered_user: Any, tmp_path: Path, delay_chart: bool
) -> None:
    """Скачанный отчёт содержит карту и график, даже если до графика не прокручивали."""
    open_session(page.context, own_data, registered_user)
    page.goto(f"{own_data.url}/ru/own-data/")
    page.locator('[data-drop-ready="true"] input[type=file]').set_input_files(str(FIXTURE))
    page.wait_for_url("**/series/")
    paused: list[Route] = []
    holding = delay_chart

    def hold_module(route: Route) -> None:
        if holding:
            paused.append(route)
        else:
            route.continue_()

    if delay_chart:
        page.route("**/js/elements/chart.js", hold_module)
    page.locator(".series-form button.button--primary[type=submit]").click()
    page.wait_for_url("**/own-data/studies/**")
    if delay_chart:
        # Карточки уже пришли, но определение графика ещё в пути.
        expect(page.locator("rl-choropleth[data-report-image]:defined")).to_have_count(1)
        expect(page.locator("rl-chart[data-report-image]:not(:defined)")).to_have_count(1)
        expect(page.locator("body")).to_have_attribute("data-report-ready", "true")
    page.locator('[popovertarget="study-report"]').click()
    with page.expect_download() as download:
        page.locator('#study-report button[value="docx"]').click()
        if delay_chart:
            # WebKit может запросить один модуль сразу из нескольких карточек.
            holding = False
            assert paused
            for route in paused:
                route.continue_()
    path = tmp_path / "study.docx"
    download.value.save_as(path)
    with zipfile.ZipFile(path) as report:
        pictures = [report.read(key) for key in report.namelist() if key.startswith("word/media/")]
    assert len(set(pictures)) == 2
    assert all(picture.startswith(b"\x89PNG\r\n\x1a\n") for picture in pictures)
