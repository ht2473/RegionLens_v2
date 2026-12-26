"""
Проверки поиска по сайту: разбор запроса, мерило из ста пятидесяти вопросов, страница
результатов с уточнением «понято как», подсказки и журнал запросов без ответа.
"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.search import parse as kinds
from apps.search.models import RETENTION_DAYS, SearchMiss
from apps.search.parse import parse

pytestmark = [pytest.mark.integration, pytest.mark.django_db]

BENCHMARK = Path(__file__).resolve().parents[1] / "fixtures" / "search" / "benchmark.json"
# Второе мерило — формулировки, которых нет в первом: правки разбора не подгоняются
# под один набор.
BLIND = BENCHMARK.with_name("blind.json")
# Классы ошибок замера 0.9.2: каждая формулировка проверяется отдельно.
CLASSES = json.loads(BENCHMARK.with_name("classes.json").read_text(encoding="utf-8"))["queries"]
# Пороги этапа 2 плана: нужный ряд в первых трёх и верный вид ответа.
SERIES_SHARE = 0.90
KIND_SHARE = 0.85

WAGE = "Y477110378:00"


@pytest.fixture
def content(reference_seed: None) -> None:
    """Глоссарий и методика — по ним отвечают «что такое» и «как считается»."""
    call_command("seed_content", verbosity=0)


def _series_found(row: dict[str, Any], reading: kinds.Reading) -> bool:
    """Нужные ряды среди предложенных: у связи — оба названных, иначе — в первых трёх."""
    candidates = list(reading.series) + [k for k in reading.alternatives if k not in reading.series]
    pool = list(reading.series) if row["kind"] == kinds.RELATION else candidates[:3]
    return all(any(key in pool for key in group) for group in row["series"])


def _kind_found(row: dict[str, Any], reading: kinds.Reading) -> bool:
    """Вид ответа, места, год и термин совпали с ожидаемыми."""
    if reading.kind != row["kind"]:
        return False
    if row["regions"] and not all(
        any(code in reading.codes for code in group) for group in row["regions"]
    ):
        return False
    if row.get("target") and reading.target != row["target"]:
        return False
    return not (row.get("year") and reading.year != row["year"])


class TestBenchmark:
    """Мерило: сто пятьдесят вопросов с ожидаемыми рядами, местами и видом ответа."""

    @pytest.mark.parametrize("path", [BENCHMARK, BLIND], ids=["benchmark", "blind"])
    def test_thresholds(self, content: None, path: Path) -> None:
        """Ряд в первых трёх — не реже 90 %, вид ответа — не реже 85 %."""
        rows = json.loads(path.read_text(encoding="utf-8"))["queries"]
        with_series = [row for row in rows if row["series"]]
        series_hits = sum(_series_found(row, parse(row["q"])) for row in with_series)
        kind_hits = sum(_kind_found(row, parse(row["q"])) for row in rows)
        assert series_hits / len(with_series) >= SERIES_SHARE
        assert kind_hits / len(rows) >= KIND_SHARE


class TestErrorClasses:
    """Классы ошибок замера 0.9.2: посторонний предмет, опечатка, слово степени, место."""

    @pytest.mark.parametrize("row", CLASSES, ids=[row["q"] for row in CLASSES])
    def test_query(self, row: dict[str, Any]) -> None:
        """Разбор совпал с ожидаемым во всём, что указано у формулировки."""
        reading = parse(row["q"])
        if "series" in row:
            assert list(reading.series[:1]) == row["series"]
        for key in row.get("not_series", []):
            assert key not in reading.series
        if "kind" in row:
            assert reading.kind == row["kind"]
        if "regions" in row:
            assert reading.codes == row["regions"]
        if "year" in row:
            assert reading.year == row["year"]
        if "composite" in row:
            assert reading.composite == row["composite"]


class TestParse:
    """Разбор запроса по правилам."""

    @pytest.mark.parametrize(
        ("place", "code"),
        [
            ("в Татарстане", "RU-TA"),
            ("в Петербурге", "RU-SPE"),
            ("в Самаре", "RU-SAM"),
            ("на Камчатке", "RU-KAM"),
        ],
    )
    def test_place_case_is_not_a_typo(self, reference_seed: None, place: str, code: str) -> None:
        """Для распознанного падежа не предлагаем исправление."""
        reading = parse(f"зарплата {place}")
        assert reading.codes == [code]
        assert not reading.corrected

    def test_nickname_and_case(self) -> None:
        """Прозвище и падеж узнаются: «в Питере» — Санкт-Петербург, «в Тыве» — Тыва."""
        assert parse("зарплата в Питере").codes == ["RU-SPE"]
        assert parse("безработица в Тыве").codes == ["RU-TY"]

    def test_preposition_is_not_a_place(self) -> None:
        """Предлог «на» не принят за сокращение НАО."""
        reading = parse("рождаемость на 2020 год")
        assert reading.codes == []
        assert reading.year == 2020

    @pytest.mark.parametrize(
        "query",
        [
            "госдолг Белгородской области на 01.11.2026",
            "государственный долг Белгородской области на 1 ноября 2026",
            "региональный долг Белгородской области на 2026-11-01",
        ],
    )
    def test_explicit_month_has_precedence_over_year(self, query: str) -> None:
        """Календарная дата разбирается полностью."""
        reading = parse(query)
        assert (reading.year, reading.month, reading.day) == (2026, 11, 1)
        assert reading.codes == ["RU-BEL"]

    def test_kinds(self) -> None:
        """Вид ответа по найденному: рейтинг, значение, сравнение, динамика, регион."""
        assert parse("где самые высокие зарплаты").kind == kinds.RANK
        assert parse("зарплата в Татарстане").kind == kinds.VALUE
        assert parse("сравнить Москву и Санкт-Петербург").codes == ["RU-MOW", "RU-SPE"]
        assert parse("как менялась зарплата").kind == kinds.TREND
        assert parse("Татарстан").kind == kinds.REGION

    def test_why_has_no_answer(self) -> None:
        """«Почему» — причин в данных нет: вопрос помечен, вид ответа не выбран."""
        reading = parse("почему падает рождаемость")
        assert reading.why
        assert reading.kind == kinds.NONE

    def test_term_without_question_word(self, content: None) -> None:
        """Термин узнаётся и без «что такое»."""
        reading = parse("разрыв сопоставимости")
        assert reading.kind == kinds.DEFINE
        assert reading.target == "comparability-break"


class TestResultsPage:
    """Страница результатов."""

    @pytest.mark.parametrize(
        ("query", "section"),
        [
            ("как считают индекс Джини", "inequality"),
            ("как считается индекс Тейла", "inequality"),
            ("как рассчитывается корреляция", "correlation"),
            ("как рассчитывается индекс Морана", "spatial"),
            ("how is the gini index calculated", "inequality"),
        ],
    )
    def test_method_by_term(self, client: Client, content: None, query: str, section: str) -> None:
        """Поиск ведёт к методу термина и не повторяет ссылку в списке страниц."""
        response = client.get(reverse("search:results"), {"q": query})
        answer = response.context["answer"]
        assert answer["link"].endswith(f"#m-{section}")
        assert all(row["href"] != answer["link"] for row in response.context["groups"]["pages"])

    def test_empty_query_shows_examples(self, client: Client) -> None:
        """Без запроса — примеры вопросов, журнал не пополняется."""
        response = client.get(reverse("search:results"))
        assert response.status_code == 200
        assert "find-form__hint" in response.content.decode()
        assert not SearchMiss.objects.exists()

    def test_rank_answer_with_chips(self, client: Client, warehouse: Any) -> None:
        """Рейтинг: первые и последние регионы и строка «понято как»."""
        response = client.get(reverse("search:results"), {"q": "где самые высокие зарплаты"})
        body = response.content.decode()
        assert response.context["answer"]["kind"] == kinds.RANK
        assert "chip--accent" in body
        assert "answer-list" in body

    def test_comparison_uses_requested_year_and_all_places(
        self, client: Client, warehouse: Any
    ) -> None:
        """Год и все территории переходят из запроса в строки и ссылку сравнения."""
        response = client.get(
            reverse("search:results"), {"q": "зарплата Москва, Татарстан, Санкт-Петербург 2020"}
        )
        answer = response.context["answer"]
        assert [line["territory"].code for line in answer["lines"]] == [
            "RU-MOW",
            "RU-TA",
            "RU-SPE",
        ]
        assert {line["year"] for line in answer["lines"]} == {2020}
        assert "year=2020" in answer["link"]

    def test_trend_preserves_both_ends(self, client: Client, warehouse: Any) -> None:
        """Карточка динамики и переход сохраняют начало и конец периода."""
        response = client.get(
            reverse("search:results"), {"q": "динамика зарплаты в Москве с 2015 по 2020"}
        )
        answer = response.context["answer"]
        assert (answer["first_year"], answer["year"]) == (2015, 2020)
        assert "from=2015" in answer["link"] and "to=2020" in answer["link"]

    def test_trend_preserves_requested_duration(self, client: Client, warehouse: Any) -> None:
        """Запрошенное число лет применяется и при разговорной формулировке."""
        response = client.get(
            reverse("search:results"), {"q": "зарплата в Москве за последние 10 лет"}
        )
        answer = response.context["answer"]
        assert answer["kind"] == kinds.TREND
        assert answer["year"] - answer["since"] == 10

    def test_unavailable_year_offers_explicit_alternative(
        self, client: Client, warehouse: Any
    ) -> None:
        """Другой год предлагается отдельным переходом."""
        response = client.get(
            reverse("search:results"), {"q": "средняя зарплата в Татарстане за 2040"}
        )
        assert response.context["answer"] is None
        assert "За 2040 год данных нет" in response.content.decode()
        assert response.context["fallback"]["href"]

    def test_ambiguous_region_offers_matching_territories(
        self, client: Client, warehouse: Any
    ) -> None:
        """Выбор региона сохраняет показатель и год."""
        response = client.get(reverse("search:results"), {"q": "население Алтая 2023"})
        assert response.context["answer"] is None
        options = response.context["place_options"]
        assert {option["label"] for option in options} == {"Республика Алтай", "Алтайский край"}
        chosen = next(option for option in options if option["label"] == "Алтайский край")
        answer = client.get(chosen["href"]).context["answer"]
        assert answer["territory"].code == "RU-ALT"
        assert answer["year"] == 2023

    def test_out_of_domain_places_do_not_trigger_a_comparison(
        self, client: Client, warehouse: Any
    ) -> None:
        """Два места в запросе о билетах остаются без статистической карточки."""
        response = client.get(reverse("search:results"), {"q": "билеты Москва Казань"})
        assert response.context["answer"] is None
        assert "выходит за рамки региональной статистики" in response.content.decode()

    def test_departures_are_not_migration_balance(self, client: Client, warehouse: Any) -> None:
        """Число выбывших и чистый прирост — разные показатели."""
        response = client.get(
            reverse("search:results"),
            {"q": "сколько людей уезжает из Новосибирской области"},
        )
        assert response.context["answer"] is None
        assert "Число выбывших не найдено" in response.content.decode()
        assert response.context["reading"].series == ("Y477110197:00",)

    @pytest.mark.parametrize("query", ["pfhgkfnf vjcrdf 2023", "зарплатавмоскве 2023"])
    def test_spelling_repair_is_reversible(
        self, client: Client, warehouse: Any, query: str
    ) -> None:
        """Восстановленное написание видимо, исходный запрос можно открыть снова."""
        response = client.get(reverse("search:results"), {"q": query})
        assert response.context["answer"]["item"].key == WAGE
        assert response.context["answer"]["territory"].code == "RU-MOW"
        original = client.get(response.context["original_url"])
        assert not original.context["reading"].corrected

    def test_removing_place_turns_value_into_rank(self, client: Client, warehouse: Any) -> None:
        """Снятое место («region=») превращает значение в регионе в рейтинг."""
        query = {"q": "зарплата в Татарстане"}
        assert client.get(reverse("search:results"), query).context["reading"].kind == kinds.VALUE
        refined = client.get(reverse("search:results"), {**query, "region": ""})
        assert refined.context["reading"].kind == kinds.RANK
        assert refined.context["reading"].codes == []

    def test_answered_place_is_not_repeated(self, client: Client, warehouse: Any) -> None:
        """Регион из ответа не повторяется отдельной группой «Регионы»."""
        response = client.get(reverse("search:results"), {"q": "зарплата в Татарстане"})
        assert response.context["answer"] is not None
        assert response.context["groups"]["regions"] == []

    def test_nothing_found_offers_examples(self, client: Client, warehouse: Any) -> None:
        """Пустая выдача — с примерами вопросов под полем и ссылкой на все показатели."""
        response = client.get(reverse("search:results"), {"q": "кхщзъ ыйцу"})
        assert not response.context["found"]
        assert "find-form__hint" in response.content.decode()

    def test_series_replaced_by_chip(self, client: Client, warehouse: Any) -> None:
        """Чип «или …» заменяет показатель; чужой ключ отбрасывается."""
        response = client.get(
            reverse("search:results"), {"q": "безработица", "series": [WAGE, "нет-такого"]}
        )
        assert response.context["reading"].series == (WAGE,)


def _refinements(reading: kinds.Reading) -> list[list[tuple[str, str]]]:
    """Уточнения, которые даёт или может подставить чип: снять, заменить, чужое значение."""
    from apps.search.constants import KIND_LABELS

    found: list[list[tuple[str, str]]] = [
        [("region", "")],
        [("region", "RU-XXX")],
        [("series", "")],
        [("series", ""), ("region", "")],
        [("year", "")],
        [("year", "abc")],
    ]
    codes = reading.codes
    found += [[("region", code) for code in codes if code != gone] for gone in codes]
    found += [[("series", key)] for key in reading.alternatives]
    found += [[("kind", kind)] for kind in KIND_LABELS] + [[("kind", "нет-такого")]]
    return found


class TestRefineNeverFails:
    """Любое уточнение чипом даёт ответ или честное «не нашлось», но не ошибку."""

    def test_every_chip_of_every_benchmark_query(self, content: None, warehouse: Any) -> None:
        """Мерило × все уточнения и все ссылки чипов уточнённой страницы."""
        from urllib.parse import urlsplit

        from django.http import QueryDict

        from apps.search import answers
        from apps.search.views import chips, refine

        rows = json.loads(BENCHMARK.read_text(encoding="utf-8"))["queries"]
        checked = 0
        for row in rows:
            reading = parse(row["q"])
            for pairs in _refinements(reading):
                params = QueryDict(mutable=True)
                params["q"] = row["q"]
                for key, value in pairs:
                    params.appendlist(key, value)
                refined = refine(reading, params)
                assert kinds.feasible(refined), (row["q"], pairs, refined.kind)
                answer = answers.build(refined)
                links = [
                    link
                    for chip in (chips(refined, params, {}) if answer else [])
                    for link in [chip.get("remove")] + [o["href"] for o in chip.get("options", [])]
                    if link
                ]
                for link in links:
                    again = refine(reading, QueryDict(urlsplit(link).query))
                    assert kinds.feasible(again), (row["q"], link, again.kind)
                    answers.build(again)
                checked += 1 + len(links)
        assert checked > len(rows) * 10

    def test_page_survives_odd_refinements(self, client: Client, warehouse: Any) -> None:
        """Случаи, падавшие с ошибкой 500: снятые места, показатель, вид без данных."""
        cases = [
            {"q": "Питер", "region": ""},
            {"q": "Москва и Татарстан", "region": ""},
            {"q": "где самые высокие зарплаты", "series": ""},
            {"q": "рождаемость", "kind": kinds.VALUE},
            {"q": "рождаемость", "kind": kinds.REGION},
            {"q": "рождаемость", "kind": kinds.RELATION},
            {"q": "Питер", "region": "RU-XXX"},
            {"q": "Москва", "kind": kinds.TREND},
        ]
        for case in cases:
            assert client.get(reverse("search:results"), case).status_code == 200, case


class TestMisses:
    """Журнал запросов без ответа."""

    def test_miss_is_recorded(self, client: Client, warehouse: Any) -> None:
        """Запрос без ответа записан без адреса и учётной записи."""
        client.get(reverse("search:results"), {"q": "где много бездомных"})
        miss = SearchMiss.objects.get()
        assert miss.text == "где много бездомных"
        assert miss.language == "ru"

    def test_questions_without_answer_by_design_are_not_misses(
        self, client: Client, warehouse: Any
    ) -> None:
        """«Почему…» и «где лучше жить» без ответа по замыслу: словарь тут ни при чём."""
        for query in ("почему падает рождаемость", "где лучше жить"):
            client.get(reverse("search:results"), {"q": query})
        assert not SearchMiss.objects.exists()

    def test_misses_are_rate_limited(
        self, client: Client, warehouse: Any, monkeypatch: Any
    ) -> None:
        """Перебор запросов с одного адреса журнал не засоряет."""
        from django.core.cache import cache

        from apps.search import views

        cache.clear()
        monkeypatch.setattr(views, "MISSES_PER_HOUR", 2)
        for number in range(3):
            client.get(reverse("search:results"), {"q": f"где много бездомных {number}"})
        assert SearchMiss.objects.count() == 2

    def test_answered_query_is_not_recorded(self, client: Client, warehouse: Any) -> None:
        """Найденный ответ в журнал не попадает."""
        client.get(reverse("search:results"), {"q": "где самые высокие зарплаты"})
        assert not SearchMiss.objects.exists()

    def test_old_records_are_removed(self) -> None:
        """Записи старше срока хранения убираются при следующей записи."""
        old = SearchMiss.objects.create(text="старый", language="ru")
        SearchMiss.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - timedelta(days=RETENTION_DAYS + 1)
        )
        SearchMiss.record("новый", "ru")
        assert list(SearchMiss.objects.values_list("text", flat=True)) == ["новый"]


class TestSuggest:
    """Подсказки быстрого перехода."""

    def test_first_item_leads_to_results(self, client: Client, warehouse: Any) -> None:
        """Первая подсказка — страница результатов с тем же запросом."""
        response = client.get(reverse("search:suggest"), {"q": "зарплата"})
        body = response.content.decode()
        assert response.status_code == 200
        assert reverse("search:results") in body

    def test_filter_lists_matching_featured_series(self, client: Client, warehouse: Any) -> None:
        """Поле «Показателей» получает ключи подходящих плиток; место без слов — не отбор."""
        body = client.get(reverse("search:suggest"), {"q": "зарплата", "filter": "1"})
        assert WAGE in body.content.decode().split("data-find-keys=")[1].split(">")[0]
        place = client.get(reverse("search:suggest"), {"q": "Татарстан", "filter": "1"})
        assert "data-find-keys" not in place.content.decode()
        plain = client.get(reverse("search:suggest"), {"q": "зарплата"})
        assert "data-find-keys" not in plain.content.decode()

    def test_short_query_gives_nothing(self, client: Client) -> None:
        """Одной буквы мало: подсказок нет, журнал не пополняется."""
        response = client.get(reverse("search:suggest"), {"q": "з"})
        assert "palette__item" not in response.content.decode()
        assert not SearchMiss.objects.exists()
