"""Браузерные проверки маршрутов, линзы и сравнения на главной."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import Page, Route, expect

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def test_questions_follow_changed_metric_and_history(
    page: Page, site: Any, warehouse_committed: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Показатель открывает первую тройку, а развёрнутая подборка остаётся целой."""
    from apps.core import showcase

    # В тестовом складе вопросов может не хватить для двух страниц.
    sample = showcase.answered_questions()[0]
    monkeypatch.setattr(
        showcase, "answered_questions", lambda *a, **kw: [sample.copy() for _ in range(6)]
    )
    page.goto(f"{site.url}/ru/?questions=1")
    cards = page.locator("rl-stories:defined .question-card:visible")
    expect(cards).to_have_count(3)
    metric = page.locator("#pair-metric")
    initial = metric.input_value()
    other = next(
        k for k in metric.locator("option").evaluate_all("os=>os.map(o=>o.value)") if k != initial
    )
    metric.select_option(other)
    expect(metric).to_have_attribute("data-current", other)
    assert "questions" not in parse_qs(urlsplit(page.url).query)
    expect(cards).to_have_count(3)
    page.go_back()
    expect(metric).to_have_attribute("data-current", initial)
    expect(page.locator(".question-grid > li").first).to_be_hidden()
    page.locator("#stories [data-all]").click()
    expect(cards).to_have_count(6)
    metric.select_option(other)
    expect(metric).to_have_attribute("data-current", other)
    expect(cards).to_have_count(6)
    assert parse_qs(urlsplit(page.url).query)["questions"] == ["all"]


def test_only_one_question_preview(
    page: Page, site: Any, warehouse_committed: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Диаграмму открывает только кнопка. Одновременно видна одна диаграмма."""
    from apps.core import showcase

    sample = showcase.answered_questions()[0]
    monkeypatch.setattr(
        showcase, "answered_questions", lambda *a, **kw: [sample.copy() for _ in range(3)]
    )
    page.goto(f"{site.url}/ru/?questions=all")
    cards = page.locator(".question-grid > li")
    opened = page.locator(".question-grid > [data-preview]")
    first = cards.first.locator("button")
    second = cards.nth(1).locator("button")
    # При прокрутке к самой кнопке край иллюстрации может уйти под шапку.
    cards.first.evaluate("el => el.scrollIntoView({block: 'center', behavior: 'instant'})")
    cards.first.locator("img").hover()
    first.hover()
    expect(first.locator("span")).to_be_visible()
    cards.first.locator("img").hover()
    cards.first.locator("a").focus()
    page.keyboard.press("Tab")
    expect(first).to_be_focused()
    expect(opened).to_have_count(0)
    expect(first.locator("span")).to_be_visible()
    first.click()
    expect(first.locator("span")).to_be_hidden()
    cards.nth(1).locator("img").hover()
    expect(first).to_have_attribute("aria-pressed", "true")
    second.click()
    expect(opened).to_have_count(1)
    expect(second).to_have_attribute("aria-pressed", "true")
    second.click()
    expect(opened).to_have_count(0)
    first.press("Enter")
    expect(opened).to_have_count(1)
    page.keyboard.press("Escape")
    expect(opened).to_have_count(0)
    first.click()
    page.locator("#home-questions").click()
    expect(opened).to_have_count(0)


def test_question_value_stays_together(page: Page, site: Any, warehouse_committed: Any) -> None:
    """Длинное название региона переносится, а число с разрядами остаётся целым."""
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{site.url}/ru/?questions=all")
    row = page.locator(".question-card__answer li").first
    expect(row).to_be_visible()
    # В тестовом складе нет сочетания длинного названия с большим значением.
    row.evaluate(
        """li => {
            li.querySelector('.question-card__name').textContent =
                'Ханты-Мансийский автономный округ — Югра'
            li.querySelector('.question-card__value').textContent = '1 234 567,8'
        }"""
    )
    page.evaluate("document.fonts.ready")
    for width in (320, 390, 720, 1024):
        page.set_viewport_size({"width": width, "height": 844})
        assert row.evaluate(
            """li => {
                const number = li.querySelector('.question-card__value')
                const range = document.createRange()
                range.selectNodeContents(number)
                return range.getClientRects().length === 1 &&
                    li.scrollWidth <= li.clientWidth + 1 &&
                    li.querySelector('.question-card__name').getBoundingClientRect().right <=
                        number.getBoundingClientRect().left
            }"""
        ), width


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


def test_fast_journey_saves_last_stop(page: Page, site: Any, warehouse_committed: Any) -> None:
    """Длинная серия переключений не исчерпывает лимит истории WebKit."""
    page.goto(f"{site.url}/ru/?place=RU-KHM&route=journey#atlas")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    place = page.locator("rl-journey:defined").evaluate("""journey => {
        const next = journey.querySelector('[data-step="1"]');
        for (let n = 0; n < 110; n++) next.click();
        return journey.querySelector('.journey__pick select').value;
    }""")
    assert place != "RU-KHM"
    expect(page).to_have_url(re.compile(rf"place={place}&route=journey#atlas$"))
    assert not errors
    page.reload()
    expect(page.locator(".journey__pick select")).to_have_value(place)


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
    download = page.locator("#lens-export-menu a[data-document]").first
    query = parse_qs(urlsplit(download.get_attribute("href") or "").query)
    assert query["regions"] == ["RU-TA"]
    years = [page.locator(selector).input_value() for selector in ("#lens-year", "#lens-right")]
    assert query["periods"] == [",".join(sorted(years))]
    page.locator("[data-lens-reset]").click()
    expect(page.locator("[data-lens-name]")).to_have_text("Россия")
    assert "lensRegion" not in parse_qs(urlsplit(page.url).query)
    assert "regions" not in parse_qs(urlsplit(download.get_attribute("href") or "").query)


def test_find_panorama_by_capital(page: Page, site: Any, warehouse_committed: Any) -> None:
    """Регион находится по центру, даже если на рисунке другая точка маршрута."""
    page.goto(f"{site.url}/ru/")
    picker = page.locator("rl-journey:defined .journey__pick select")
    picker.press("Enter")
    dialog = page.locator(".place-dialog")
    field = dialog.locator("input")
    expect(dialog.locator("[data-groups] button")).to_have_text(["Регионы", "Маршруты"])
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


@pytest.mark.parametrize("language", ["ru", "en"])
def test_find_panorama_by_landmark(
    page: Page, site: Any, warehouse_committed: Any, language: str
) -> None:
    """Поиск по объекту сохраняет город в ленте и выбирает нужный рисунок."""
    query, label, city = (
        ("жар птицами", "Дом с жар-птицами", "Томск")
        if language == "ru"
        else ("firebirds", "House with Firebirds", "Tomsk")
    )
    page.goto(f"{site.url}/{language}/?place=RU-KAM&route=journey")
    picker = page.locator("rl-journey:defined .journey__pick select")
    current = page.locator(".journey__stop[aria-current=true]")
    expect(current).to_have_attribute("data-place", "RU-KAM")
    picker.press("Enter")
    field = page.locator(".place-dialog input")
    field.fill(query)
    expect(page.locator("#place-list button:visible")).to_have_count(1)
    field.press("Enter")
    expect(picker).to_have_value("RU-TOM")
    expect(page.locator(".journey__pin")).to_have_text(label)
    expect(current).to_have_attribute("data-place", "RU-TOM")
    expect(current.locator("strong")).to_have_text(city)
    expect(current.locator("img")).to_have_attribute("src", re.compile(r"/atlas/tom\.svg"))
    expect(page.locator(".journey__scene")).to_have_attribute("src", re.compile(r"/atlas/tom\.svg"))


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
    expect(active).to_have_attribute("data-place", "RU-NIZ")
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


def test_mobile_passport_panorama_fills_header(
    page: Page, site: Any, warehouse_committed: Any
) -> None:
    """При object-fit: contain неверная высота оставляла полосу слева от рисунка."""
    page.goto(f"{site.url}/ru/regions/respublika-tatarstan/")
    image = page.locator(".section-landscape--passport > img")
    image.evaluate("img => img.decode()")
    for width in (320, 390, 600):
        page.set_viewport_size({"width": width, "height": 850})
        assert image.evaluate("""img => {
            const box = img.getBoundingClientRect();
            const header = img.parentElement.getBoundingClientRect();
            const height = header.width * img.naturalHeight / img.naturalWidth;
            return Math.abs(box.width - header.width) < 1 && Math.abs(box.height - height) < 1
                && Math.abs(box.bottom - header.bottom) < 1;
        }""")


def test_journey_medallions(page: Page, site: Any, warehouse_committed: Any) -> None:
    """Соседняя миниатюра выбирает город, текущая продолжает маршрут."""
    page.emulate_media(reduced_motion="reduce")
    page.goto(f"{site.url}/ru/?place=RU-AST&route=journey")
    stops = page.locator("rl-journey:defined .journey__stop")
    active = page.locator('.journey__stop[aria-current="true"]')
    expect(active).to_have_attribute("data-place", "RU-AST")
    second = stops.nth(1).get_attribute("data-place")
    third = stops.nth(2).get_attribute("data-place")
    assert second and third
    stops.nth(1).hover()
    expect(stops.nth(1).locator("img")).to_have_css("outline-width", "3px")
    stops.nth(1).locator("img").click()
    expect(active).to_have_attribute("data-place", second)
    page.set_viewport_size({"width": 390, "height": 844})
    active.locator("img").click()
    expect(active).to_have_attribute("data-place", third)
    lens = page.locator("rl-sight[data-hint]")
    expect(lens).to_have_count(1)
    button = lens.locator("[data-sight-open]")
    assert button.evaluate(
        """el => {
            const ring = getComputedStyle(el, '::after')
            return ring.animationName === 'sight-ring' && ring.animationIterationCount === '2'
                && ring.transform === 'none'
        }"""
    )
    button.focus()
    expect(lens).to_have_count(0)


def test_sight_without_https(page: Page, site: Any, warehouse_committed: Any) -> None:
    """Если адрес источника некорректен, остаётся текст без ссылки от прошлого места."""
    page.route(
        "**/showcase/sight/?*",
        lambda route: route.fulfill(json={"fact": "Самара", "url": "http://example.org/"}),
    )
    page.goto(f"{site.url}/ru/?place=RU-TA&route=journey")
    button = page.locator("rl-sight [data-sight-open]")
    dialog = page.locator("rl-sight dialog")
    source = dialog.locator("[data-source]")
    button.click()
    expect(source).to_have_attribute("href", re.compile("^https://"))
    page.keyboard.press("Escape")
    page.locator(".journey__pick select").select_option("RU-SAM")
    button.click()
    expect(dialog.locator("p")).to_have_text("Самара")
    expect(source).to_be_hidden()
    assert source.get_attribute("href") is None


def test_sight_retry_and_cache(page: Page, site: Any, warehouse_committed: Any) -> None:
    """После ошибки можно повторить запрос, при возврате справка уже загружена."""
    from apps.core.templatetags.sights import panoramas

    calls = []

    def answer(route: Route) -> None:
        calls.append(route.request.url)
        if len(calls) == 1:
            route.fulfill(status=503)
        else:
            route.continue_()

    page.route("**/showcase/sight/?*", answer)
    page.goto(f"{site.url}/ru/?place=RU-TA&route=journey")
    button = page.locator("rl-sight [data-sight-open]")
    dialog = page.locator("rl-sight dialog")
    button.click()
    expect(dialog.locator("p")).to_have_text(panoramas("ru")["RU-TA"]["fact"])
    assert not calls
    page.keyboard.press("Escape")
    page.locator(".journey__pick select").select_option("RU-SAM")
    button.click()
    expect(dialog.locator("[data-source]")).to_be_hidden()
    dialog.locator("[data-retry]").click()
    item = panoramas("ru")["RU-SAM"]
    expect(dialog.locator("p")).to_have_text(item["fact"])
    expect(dialog.locator("[data-source]")).to_have_attribute("href", item["url"])
    page.keyboard.press("Escape")
    button.click()
    expect(dialog.locator("p")).to_have_text(item["fact"])
    assert len(calls) == 2


def test_late_sight_does_not_replace_current_fact(
    page: Page, site: Any, warehouse_committed: Any
) -> None:
    """Запоздавший ответ не должен подменять текст и источник другой панорамы."""
    from apps.core.templatetags.sights import panoramas

    page.goto(f"{site.url}/ru/?place=RU-TA&route=journey")
    page.evaluate("""() => {
        const request = window.fetch;
        window.fetch = async (url, options) => {
            const response = await request(url, options);
            if (String(url).includes('place=RU-SAM')) {
                const data = await response.json();
                response.json = () => new Promise(resolve => {
                    window.finishSight = () => resolve(data);
                });
            }
            return response;
        };
    }""")
    select = page.locator(".journey__pick select")
    button = page.locator("rl-sight [data-sight-open]")
    dialog = page.locator("rl-sight dialog")
    select.select_option("RU-SAM")
    button.click()
    page.wait_for_function("() => !!window.finishSight")
    page.keyboard.press("Escape")
    select.select_option("RU-SMO")
    button.click()
    item = panoramas("ru")["RU-SMO"]
    expect(dialog.locator("p")).to_have_text(item["fact"])
    page.evaluate("() => window.finishSight()")
    expect(dialog.locator("p")).to_have_text(item["fact"])
    expect(dialog.locator("[data-source]")).to_have_attribute("href", item["url"])


def test_passport_landmark(page: Page, site: Any, warehouse_committed: Any) -> None:
    """Рисунок в справке сохраняет свои пропорции и доступен на телефоне."""
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{site.url}/ru/regions/respublika-tatarstan/")
    page.locator("rl-sight [data-sight-open]").click()
    image = page.locator("rl-sight dialog img")
    expect(image).to_be_visible()
    image.evaluate("el => el.decode()")
    assert image.evaluate(
        "el => getComputedStyle(el).position === 'static' && el.clientWidth > 200"
    )
    page.keyboard.press("Escape")
    expect(image).not_to_be_visible()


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
    """В выборе панорамы доступны места и маршруты, а рейтинги вынесены из списка."""
    page.goto(f"{site.url}/ru/")
    routes = page.locator("rl-journey:defined .journey__count select")
    routes.press("Enter")
    dialog = page.locator(".place-dialog")
    field = dialog.locator("input")
    expect(dialog.locator("[data-groups] button")).to_have_text(["Регионы", "Маршруты"])
    field.fill("зарплата")
    expect(dialog.locator("#place-list button:visible")).to_have_count(0)
    expect(dialog.locator("[role=status]")).to_be_visible()
    field.fill("астрахань")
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


def test_mark_plays_once_and_respects_reduced_motion(page: Page, site: Any) -> None:
    """Анимация знака относится только к шапке, повторный показ не нужен."""
    page.add_init_script("""
        window.markFrames = [];
        const animate = Element.prototype.animate;
        Element.prototype.animate = function(frames, options) {
            if (this.closest('.brand')) {
                const end = options.delay + options.duration;
                window.markFrames.push([!!this.closest('header'), end]);
            }
            return animate.call(this, frames, options);
        };
    """)
    page.emulate_media(reduced_motion="no-preference")
    page.goto(f"{site.url}/ru/analytics/")
    assert page.evaluate("window.markFrames.length") == 4
    assert page.evaluate("window.markFrames.every(([inHeader, end]) => inHeader && end <= 700)")
    page.reload()
    page.wait_for_selector("header .brand .sun", state="attached")
    assert page.evaluate("window.markFrames") == []
    page.evaluate("localStorage.removeItem('regionlens:lens-shown')")
    page.emulate_media(reduced_motion="reduce")
    page.reload()
    assert page.evaluate("window.markFrames") == []
    expect(page.locator("header .brand .sun")).to_be_visible()


def test_chart_motion_changes_without_reload(
    page: Page, site: Any, warehouse_committed: Any
) -> None:
    """Смена темы не повторяет появление линий, сокращение движения действует сразу."""
    page.emulate_media(reduced_motion="no-preference")
    page.goto(f"{site.url}/ru/analytics/inequality/")
    chart = page.locator("rl-chart").first
    chart.scroll_into_view_if_needed()
    expect(chart.locator("canvas").first).to_be_visible()
    assert chart.evaluate("el => el.instance.getOption().animation")
    page.locator(".theme-menu__trigger").click()
    page.locator(".theme-menu [data-theme-choice=dark]").click()

    # Смена темы и системной настройки доставляется на следующем кадре.
    def motion() -> list[float]:
        return chart.evaluate("""async el => {
            await new Promise(requestAnimationFrame);
            await new Promise(requestAnimationFrame);
            const opt = el.instance.getOption();
            return [opt.animation, opt.animationDuration, opt.animationDurationUpdate,
                    opt.tooltip[0].transitionDuration];
        }""")

    assert motion() == [True, 0, 200, 0.12]
    page.emulate_media(reduced_motion="reduce")
    assert motion() == [False, 0, 0, 0]
    page.emulate_media(reduced_motion="no-preference")
    assert motion() == [True, 0, 200, 0.12]
    expect(chart.locator("canvas").first).to_be_visible()


@pytest.mark.parametrize("region", ["KHM", "ROS"])
def test_panorama_changes_theme_with_page(
    page: Page, site: Any, warehouse_committed: Any, region: str
) -> None:
    """Проверяем сам кадр, поскольку в WebKit адрес мог измениться без смены палитры."""
    page.emulate_media(color_scheme="light")
    page.goto(f"{site.url}/ru/?place=RU-{region}&route=journey")
    page.wait_for_selector("rl-journey:defined")
    image = page.locator(".journey__scene")

    def brightness() -> int:
        return image.evaluate("""async img => {
            await img.decode();
            await new Promise(requestAnimationFrame);
            const canvas = document.createElement('canvas');
            const ctx = canvas.getContext('2d');
            ctx.drawImage(img, 0, 0, 120, 56);
            const bytes = ctx.getImageData(0, 0, 120, 56).data;
            return bytes.reduce((sum, b, i) => sum + (i % 4 === 3 ? 0 : b), 0);
        }""")

    day = brightness()

    def check_palette(*, night: bool) -> None:
        # После decode() WebKit иногда ещё один кадр показывает прежнюю тему.
        for _ in range(30):
            value = brightness()
            if value < day if night else value == day:
                return
        pytest.fail(f"Палитра не обновилась. Дневной кадр {day}, текущий {value}")

    for mode in ("dark", "light"):
        page.locator(".theme-menu__trigger").click()
        page.locator(f".theme-menu [data-theme-choice={mode}]").click()
        if mode == "dark":
            check_palette(night=True)
            page.locator(".journey [data-step='1']").click()
            expect(image).to_have_attribute("src", re.compile("#night-mode$"))
            page.locator(".journey [data-step='-1']").click()
        else:
            check_palette(night=False)

    # Системная тема не должна влиять на выбранную палитру, включая отражения в воде.
    page.emulate_media(color_scheme="dark")
    page.reload()
    expect(image).to_have_attribute("src", re.compile(rf"/{region.lower()}\.svg#day-mode$"))
    check_palette(night=False)


def test_slow_panorama_drops_previous_region(
    page: Page, site: Any, warehouse_committed: Any
) -> None:
    """Пока загружается Камчатка, под её подписью не должен оставаться Томск."""
    page.goto(f"{site.url}/ru/?place=RU-TOM&route=journey")
    image = page.locator("rl-journey:defined .journey__scene")
    image.evaluate("img => img.decode()")
    expect(image).to_have_attribute("src", re.compile(r"/tom\.svg#"))
    pending: list[Route] = []

    def hold(route: Route) -> None:
        pending.append(route)

    page.route("**/atlas/kam.svg*", hold)
    picker = page.locator(".journey__pick select")
    with page.expect_request("**/atlas/kam.svg*"):
        picker.select_option("RU-KAM")
    expect(page.locator(".journey__pin")).to_contain_text("Три Брата")
    expect(image).to_have_js_property("complete", False)
    assert "tom.svg" not in image.evaluate("img => img.currentSrc")
    for route in pending:
        route.abort()
    expect(image).to_have_js_property("complete", True)
    expect(image).to_have_js_property("naturalWidth", 0)
    page.unroute("**/atlas/kam.svg*")
    picker.select_option("RU-IRK")
    image.evaluate("img => img.decode()")
    expect(image).to_have_attribute("src", re.compile(r"/irk\.svg#"))
    expect(page.locator(".journey__pin")).to_contain_text("Байкал")


def test_chart_loading_keeps_swap_in_place(page: Page, site: Any, warehouse_committed: Any) -> None:
    """Появление кнопок выгрузки графика не уводит кнопку из-под указателя."""
    page.set_viewport_size({"width": 1280, "height": 720})
    pending: list[Route] = []

    def hold_library(route: Route) -> None:
        pending.append(route)

    page.route("**/echarts.min.js*", hold_library)
    page.goto(f"{site.url}/ru/", wait_until="domcontentloaded")
    page.wait_for_selector("rl-journey:defined")
    page.evaluate("document.fonts.ready")
    swap = page.locator("#pair-swap")
    swap.scroll_into_view_if_needed()
    for _ in range(100):
        if pending:
            break
        page.wait_for_timeout(50)
    assert pending
    position = """el => el.getBoundingClientRect().top -
                          el.closest('.pair-grid').getBoundingClientRect().top"""
    before = swap.evaluate(position)
    pending[0].continue_()
    expect(page.locator("#pair .chart-save-group")).to_be_visible()
    assert abs(swap.evaluate(position) - before) <= 1
