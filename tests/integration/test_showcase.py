"""Проверки витрины: живая карта, карточка региона, главное о стране."""

from __future__ import annotations

import json
from typing import Any

import pytest
from django.contrib.staticfiles import finders
from django.test import Client
from django.urls import reverse

from apps.catalog.models import Territory
from apps.catalog.passport import ordinal
from apps.core import atlas, showcase, showcase_pair
from apps.core.charts import sparkline_path
from apps.warehouse.queries import featured_set, ranking_table

pytestmark = [pytest.mark.integration, pytest.mark.django_db]

WAGE = "Y477110378:00"
UNEMPLOYMENT = "Y477110418:00"


def _state(content: str) -> dict[str, Any]:
    """Состояние живой карты, встроенное в разметку."""
    start = content.index('id="live-map-state"')
    body = content[content.index(">", start) + 1 : content.index("</script>", start)]
    return json.loads(body)


class TestLiveSeries:
    """Какие показатели открываются на живой карте."""

    def test_only_headline_questions(self) -> None:
        """На карте — главные показатели с вопросом-входом: вопрос делает их понятными."""
        items = showcase.live_series()
        assert items
        assert all(item.headline and item.question_ru for item in items)

    def test_home_role_opens_the_map(self) -> None:
        """Без ключа карта открывается рядом с ролью ``home``."""
        chosen = showcase.resolve_live_series(None)
        assert chosen is not None
        assert chosen.role == "home"

    def test_foreign_key_does_not_open_arbitrary_series(self) -> None:
        """Ключ ряда вне живой карты не открывает произвольный ряд из полного перечня."""
        population = next(item for item in featured_set().series if item.role == "population")
        chosen = showcase.resolve_live_series(population.key)
        assert chosen is not None
        assert chosen.key != population.key


class TestScaleEnds:
    """Концы шкалы живой карты подписаны оценкой там, где она проверена."""

    def test_negative_series_is_better_at_the_low_end(self) -> None:
        """У безработицы меньше — лучше: самый насыщенный цвет — это хуже."""
        item = showcase.resolve_live_series(UNEMPLOYMENT)
        assert item is not None
        ends = showcase.scale_ends(item)
        assert (ends["low_tone"], ends["high_tone"]) == ("good", "bad")

    def test_positive_series_is_better_at_the_high_end(self) -> None:
        """У зарплаты больше — лучше."""
        item = showcase.resolve_live_series(WAGE)
        assert item is not None
        ends = showcase.scale_ends(item)
        assert (ends["low_tone"], ends["high_tone"]) == ("bad", "good")

    def test_absolute_series_is_not_assessed(self) -> None:
        """У абсолютной величины оценки нет: «больше» у численности не лучше и не хуже."""
        population = next(item for item in featured_set().series if item.role == "population")
        assert showcase.scale_ends(population) == {
            "low": "",
            "low_tone": "",
            "high": "",
            "high_tone": "",
        }


class TestFrames:
    """Кадры живой карты собираются сервером целиком."""

    def test_every_year_covers_every_region(self, warehouse: Any) -> None:
        """В каждом кадре по одной записи на субъект карты — в одном порядке."""
        item = showcase.resolve_live_series(WAGE)
        assert item is not None
        frames = showcase.live_frames(item)
        codes = frames["codes"]
        assert len(codes) == Territory.objects.comparable().count()
        assert frames["years"]
        for year in frames["years"]:
            frame = frames["frames"][str(year)]
            for field in ("classes", "values", "places", "standings", "tones", "versus"):
                assert len(frame[field]) == len(codes), field
            assert frame["legend"]
            assert frame["highest"] and frame["lowest"]

    def test_classes_follow_the_palette(self, warehouse: Any) -> None:
        """Номер класса указывает на переменную шкалы из того же кадра."""
        item = showcase.resolve_live_series(WAGE)
        assert item is not None
        frame = showcase.live_frames(item)["frames"][str(showcase.live_frames(item)["years"][-1])]
        used = {index for index in frame["classes"] if index is not None}
        assert used <= set(range(len(frame["palette"])))
        assert all(colour.startswith("--scale-seq-") for colour in frame["palette"])

    def test_percent_series_compared_in_points(self, warehouse: Any) -> None:
        """Процентная величина сравнивается со страной в процентных пунктах."""
        item = showcase.resolve_live_series(UNEMPLOYMENT)
        assert item is not None and item.key == UNEMPLOYMENT
        frames = showcase.live_frames(item)
        frame = frames["frames"][str(frames["years"][-1])]
        phrases = [text for text in frame["versus"] if text and text != "на уровне России"]
        assert phrases
        assert all("п. п." in text for text in phrases)

    def test_endpoint_returns_all_years(self, client: Client, warehouse: Any) -> None:
        """Ответ для ползунка — все годы разом, с разрешением хранить его."""
        response = client.get(reverse("core:home-frames"), {"series": WAGE})
        assert response.status_code == 200
        payload = response.json()
        assert payload["series"] == WAGE
        assert set(payload["frames"]) == {str(year) for year in payload["years"]}
        assert "public" in response["Cache-Control"]


def test_atlas_reports_agree(client: Client, warehouse: Any) -> None:
    """Режимы используют один год и одних субъектов, меньшая безработица выше."""
    url = reverse("core:home")
    params = {"series": UNEMPLOYMENT, "display": "ranking"}
    context = client.get(url, params).context
    year = context["live"]["year"]
    rows = context["report"]["rows"]
    ordered = ranking_table(UNEMPLOYMENT, year, ascending=True)
    assert [r["place"] for r in rows] == [r["rank_asc"] for r in ordered]
    assert all(0 <= float(r["share"]) <= 1 for r in rows)
    table = client.get(url, {**params, "display": "table"}).context["report"]
    assert {r["name"]: r["value"] for r in table["rows"] if r["place"]} == {
        r["name"]: r["value"] for r in rows
    }
    hist = client.get(url, {**params, "display": "distribution"}).context["report"]
    assert sum(group["count"] for group in hist["bins"]) == len(rows)


class TestHomePage:
    """Витрина целиком."""

    def test_region_overview(self, client: Client, warehouse: Any) -> None:
        """При первом входе на карте нет предвыбранного показателя и его шкалы."""
        content = client.get(reverse("core:home")).content.decode("utf-8")
        state = _state(content)
        assert not state["series"]
        assert "year" not in state and "home-map-year" not in content
        assert (
            len(state["codes"]) == len(state["capitals"]) == Territory.objects.comparable().count()
        )
        assert "data-geo-map" in content

    def test_live_map_is_embedded(self, client: Client, warehouse: Any) -> None:
        """Карта нарисована сервером, кадр выбранного года встроен в разметку."""
        response = client.get(reverse("core:home"), {"series": WAGE})
        content = response.content.decode("utf-8")
        assert "<rl-live-map" in content
        assert "data-geo-map" in content
        state = _state(content)
        assert state["series"] == WAGE
        assert state["year"] == state["years"][-1]
        assert state["framesUrl"].startswith(reverse("core:home-frames"))

    def test_year_from_address(self, client: Client, warehouse: Any) -> None:
        """Год из адреса открывает карту за этот год: вид экрана адресуем ссылкой."""
        years = _state(client.get(reverse("core:home"), {"series": WAGE}).content.decode("utf-8"))[
            "years"
        ]
        early = years[0]
        content = client.get(reverse("core:home"), {"series": WAGE, "year": early}).content
        assert _state(content.decode("utf-8"))["year"] == early

    def test_choice_replaces_only_the_map(self, client: Client, warehouse: Any) -> None:
        """Смена показателя отдаёт один блок карты, а не страницу целиком."""
        response = client.get(
            reverse("core:home"),
            {"series": UNEMPLOYMENT},
            HTTP_HX_REQUEST="true",
            HTTP_HX_TARGET=showcase.LIVE_MAP_ID,
        )
        content = response.content.decode("utf-8")
        assert content.lstrip().startswith("<rl-live-map")
        assert "<html" not in content
        assert _state(content)["series"] == UNEMPLOYMENT

    def test_country_tiles_use_points_for_percentages(self, client: Client, warehouse: Any) -> None:
        """Изменение процентной величины на плитке страны — в процентных пунктах."""
        tiles = client.get(reverse("core:home")).context["tiles"]
        assert tiles
        for tile in tiles:
            if tile["series"].is_percentage and tile["change"]:
                assert tile["change"].endswith("п. п.")
            elif tile["change"]:
                assert tile["change"].endswith("%")

    def test_search_field_replaces_header_search(self, client: Client, warehouse: Any) -> None:
        """Поиск главной — поле на первом экране рядом со ссылками на каталоги."""
        content = client.get(reverse("core:home")).content.decode("utf-8")
        assert 'class="find-form"' in content
        assert reverse("catalog:territory-list") in content
        assert reverse("catalog:indicator-list") in content
        assert "palette-trigger" not in content

    def test_questions_show_my_place(self, warehouse: Any) -> None:
        """Карточки «где больше» не повторяют карту и называют место моего региона."""
        on_map = {item.key for item in showcase.live_series()}
        cards = showcase.answered_questions("RU-TA")
        assert 0 < len(cards) <= showcase.HOME_QUESTIONS
        assert all(card["series"].key not in on_map for card in cards)
        assert any(card["mine"] for card in cards)
        assert not any(card["mine"] for card in showcase.answered_questions())


@pytest.mark.parametrize("language", ["ru", "en"])
def test_sight_details(client: Client, language: str) -> None:
    """Справка отдаёт только текст и источник выбранного места."""
    from apps.core.templatetags.sights import panoramas

    url = f"/{language}/showcase/sight/"
    for code, record in panoramas(language).items():
        response = client.get(url, {"place": code})
        assert response.json() == {"fact": record["fact"], "url": record["url"]}
        assert "no-store" in response["Cache-Control"]
    assert client.get(url, {"place": "unknown"}).status_code == 404


def test_sight_index(client: Client, warehouse: Any) -> None:
    """Для поиска остаются все названия. Текст встроен только для открытой панорамы."""
    from apps.core.templatetags.sights import panoramas

    html = client.get(reverse("core:home"), {"place": "RU-TA", "route": "journey"}).text
    records = json.loads(
        html.split('id="sight-data" type="application/json">')[1].split("</script>")[0]
    )
    source = panoramas("ru")
    assert set(records) == set(source)
    for code, item in records.items():
        assert item["title"] == source[code]["title"]
        assert item["anchor"] == source[code]["anchor"]
    assert [code for code, item in records.items() if "fact" in item] == ["RU-TA"]


class TestAtlas:
    """Реальные данные маршрутов, двух лет и сравнения на витрине."""

    def test_home_selections_and_preview_scale(self, client: Client, warehouse: Any) -> None:
        """Списки независимы. Обложки и деления графика привязаны к ответу на вопрос."""
        assert len(set(showcase_pair.PAIR_KEYS)) == 10
        assert list(showcase.QUESTIONS) == list(atlas.COVERS)
        assert len(showcase.QUESTIONS) == showcase.HOME_QUESTIONS == 12
        response = client.get(reverse("core:home"))
        assert response.content.count(b'id="export-menu"') == 1
        assert response.context["pair_choices"]
        for card in response.context["questions"]:
            bars = card["answer"][: showcase.ANSWER_TOP]
            rows = ranking_table(card["series"].key, card["year"])[: len(bars)]
            peak = max(abs(row["value"]) for row in rows) or 1
            for bar, row in zip(bars, rows, strict=True):
                assert float(bar["share"]) == pytest.approx(abs(row["value"]) / peak, abs=1e-6)
                assert bar["negative"] == (row["value"] < 0)

    def test_answer_uses_the_displayed_year_and_order(self, warehouse: Any) -> None:
        """Место моего региона, первая тройка и пара относятся к одному срезу."""
        sample = showcase.answered_questions()[0]["series"]
        year = showcase.ranked_years(sample.key)[0]
        rows = ranking_table(sample.key, year)
        first, last = rows[0], rows[-1]
        pair = first["territory_code"], last["territory_code"]
        card = showcase.answered_questions(pair[1], pair=pair, period=year)[0]
        assert card["year"] == year
        assert card["href"].endswith(f"&year={year}&order=desc")
        assert card["mine"] == f"{ordinal(last['rank_desc'])} место из {len(rows)}"
        assert [row["place"] for row in card["answer"]] == [
            row["rank_desc"] for row in [*rows[: showcase.ANSWER_TOP], last]
        ]
        assert [row["side"] for row in card["answer"]] == [1, 0, 0, 2]

    def test_routes_only_include_mapped_regions(self, client: Client, warehouse: Any) -> None:
        response = client.get(reverse("core:home"))
        route = response.context["route"]
        codes = set(response.context["live"]["state"]["codes"])
        assert set(route["routes"]["journey"]["stops"]) == codes
        assert {place["code"] for place in route["scenes"]} == codes
        assert all(place["image"] and place["caption"] for place in route["scenes"])
        images = {place["image"] for place in route["scenes"]}
        assert len(images) == len(codes)
        for code in codes:
            assert finders.find(f"img/atlas/{code[3:].lower()}.svg")
        cards = response.context["questions"]
        covers = {card["image"] for card in cards}
        assert len(covers) == len(cards)
        assert not covers & images
        for card in cards:
            topic = atlas.COVERS[card["series"].key]
            assert finders.find(f"img/atlas/topics/{topic}.svg")
        for item in showcase.live_series():
            payload = client.get(reverse("core:home-route"), {"series": item.key}).json()
            assert set(payload["stops"]) <= codes
            assert list(payload["values"]) == payload["stops"]
            rows = ranking_table(item.key, payload["year"], ascending=item.polarity == "negative")
            assert payload["stops"] == [row["territory_code"] for row in rows]
        assert client.get(reverse("core:home-route")).status_code == 404
        assert client.get(reverse("core:home-route"), {"series": "unknown"}).status_code == 404

    def test_lens_shares_one_scale_and_keeps_gaps(self, client: Client, warehouse: Any) -> None:
        frames = showcase.live_frames(next(s for s in showcase.live_series() if s.key == WAGE))
        first = frames["years"][0]
        address = reverse("core:home-frames")
        data = client.get(address, {"series": WAGE, "basis": first}).json()["scales"]
        assert data[str(first)]["left"] == data[str(first)]["right"]
        for year, pair in data.items():
            for side, period in (("left", str(first)), ("right", year)):
                row = frames["frames"][period]["values"]
                assert len(pair[side]) == len(row)
                for value, group in zip(row, pair[side], strict=True):
                    assert (group is None) == (value == "")
                    if group is not None:
                        assert 0 <= group < len(pair["palette"])
        assert client.get(address, {"series": WAGE, "basis": 0}).status_code == 404

    def test_empty_questions_clear_previous_cards(
        self, client: Client, warehouse: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """При пустой подборке старые карточки уходят, место для следующей остаётся."""
        monkeypatch.setattr(showcase, "answered_questions", lambda *args, **kwargs: [])
        response = client.get(
            reverse("core:home"),
            {"metric": WAGE},
            HTTP_HX_TARGET="pair",
            HTTP_HX_REQUEST="true",
        )
        body = response.content.decode()
        assert '<div id="stories" hidden hx-swap-oob="outerHTML"></div>' in body
        assert "story-cover" not in body

    def test_pair_is_restorable_and_limits_input(self, client: Client, warehouse: Any) -> None:
        address = reverse("core:home")
        params = {"metric": WAGE, "left": "RU-TA", "right": "RU-TA", "period": "bad"}
        pair = client.get(address, params).context["pair"]
        first, second = (row["code"] for row in pair["rows"])
        assert first != second
        assert pair["year"] == pair["years"][-1]
        response = client.get(
            address,
            {**params, "right": second, "national": "0", "swap": "1"},
            HTTP_HX_TARGET="pair",
            HTTP_HX_REQUEST="true",
        )
        assert "<html" not in response.content.decode()
        assert 'id="stories"' in response.content.decode()
        restored = client.get(response["HX-Push-Url"]).context["pair"]
        assert restored["rows"] == response.context["pair"]["rows"]
        assert restored["rows"][0]["code"] == second
        assert not restored["country"]


class TestTerritoryCard:
    """Карточка региона во всплывающей панели."""

    def test_chosen_series_goes_first(self, client: Client, warehouse: Any) -> None:
        """Показатель, открытый на карте, стоит в карточке первым."""
        territory = Territory.objects.get(code="RU-TA")
        response = client.get(
            reverse("catalog:territory-card", kwargs={"slug": territory.slug}),
            {"series": UNEMPLOYMENT},
        )
        assert response.status_code == 200
        positions = response.context["positions"]
        assert positions
        assert positions[0].series.key == UNEMPLOYMENT
        content = response.content.decode("utf-8")
        assert "<html" not in content
        assert reverse("catalog:territory-detail", kwargs={"slug": territory.slug}) in content

    def test_only_regions_have_cards(self, client: Client, warehouse: Any) -> None:
        """У страны и округов карточки нет: на живой карте их не выбрать."""
        country = Territory.objects.get(code="RU")
        response = client.get(reverse("catalog:territory-card", kwargs={"slug": country.slug}))
        assert response.status_code == 404


class TestSparkline:
    """Миниатюрный график плитки."""

    def test_gap_breaks_the_line(self) -> None:
        """Пропуск разрывает линию: путь начинается заново после отсутствующего года."""
        spark = sparkline_path([1.0, 2.0, None, 3.0, 4.0])
        assert spark is not None
        assert spark["path"].count("M") == 2

    def test_single_point_draws_nothing(self) -> None:
        """По одной точке линии нет."""
        assert sparkline_path([None, 5.0, None]) is None
