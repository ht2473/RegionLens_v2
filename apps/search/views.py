"""Страница результатов поиска и подсказки быстрого перехода."""

from __future__ import annotations

from dataclasses import replace
from typing import Any
from urllib.parse import urlencode

from django.http import HttpRequest, HttpResponse, QueryDict
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

from apps.core.navigation import Crumb
from apps.core.throttle import allow
from apps.core.views import BreadcrumbMixin
from apps.search import answers, parse, results
from apps.search.constants import EXAMPLES, KIND_LABELS
from apps.search.models import MAX_QUERY_LENGTH, SearchMiss
from apps.search.places import Place

# Наименьшая длина запроса.
MIN_QUERY_LENGTH = 2
YEAR_DIGITS = 4
# Сколько подсказок каждой группы в быстром переходе.
SUGGEST_LIMIT = 4
# Записей журнала промахов в час с адреса: перебор запросов журнал не засорит.
MISSES_PER_HOUR = 60


def _query(request: HttpRequest) -> str:
    """Текст запроса в допустимой длине."""
    return request.GET.get("q", "").strip()[:MAX_QUERY_LENGTH]


def _home_code(request: HttpRequest) -> str | None:
    """Код моего региона."""
    from apps.accounts.region import my_region

    region = my_region(request)
    return region.code if region else None


def refine(reading: parse.Reading, params: QueryDict) -> parse.Reading:
    """
    Применить уточнения из чипов «понято как»: показатель, места, год, вид ответа.

    Пустое значение параметра — уточнение «без»: ``region=`` снимает места, ``year=`` — год.
    """
    from apps.catalog.models import Territory
    from apps.warehouse.queries import featured_set

    changes: dict[str, Any] = {}
    if "series" in params:
        from apps.catalog.models import Series

        wanted_series = tuple(dict.fromkeys(params.getlist("series")[: parse.PAIR]))
        featured = featured_set().by_key()
        known = set(Series.objects.filter(key__in=wanted_series).values_list("key", flat=True))
        changes["series"] = tuple(key for key in wanted_series if key in known or key in featured)
        changes["catalog"] = any(key not in featured for key in changes["series"])
        changes["choices"] = ()
    if "region" in params:
        from apps.catalog.selectors import MAX_COMPARE

        wanted = list(dict.fromkeys(code for code in params.getlist("region") if code))[
            :MAX_COMPARE
        ]
        valid = set(Territory.objects.filter(code__in=wanted).values_list("code", flat=True))
        changes["places"] = tuple(Place((code,), -1, -1) for code in wanted if code in valid)
    elif "place" in params:
        selected = dict(value.split(":", 1) for value in params.getlist("place") if ":" in value)
        changes["places"] = tuple(
            Place((code,), place.start, place.end)
            if (code := selected.get(str(index))) in place.codes
            else place
            for index, place in enumerate(reading.places)
        )
    if "year" in params:
        year = params.get("year", "")
        changes["year"] = (
            int(year) if year.isascii() and len(year) == YEAR_DIGITS and year.isdigit() else None
        )
        changes.update(first_year=None, duration=None, month=None, day=None)
    if not changes and "kind" not in params:
        return reading
    refined = replace(reading, **changes)
    kind = params.get("kind", "")
    if kind in KIND_LABELS and parse.feasible(refined, kind):
        return replace(refined, kind=kind)
    if "places" not in changes and "series" not in changes:
        return refined
    return replace(refined, kind=parse.reconsider(refined))


def _link(params: QueryDict, **changes: Any) -> str:
    """Адрес страницы результатов с изменёнными параметрами; ``None`` — параметр снять."""
    current = params.copy()
    for key, value in changes.items():
        current.pop(key, None)
        if value is None:
            continue
        current.setlist(key, value if isinstance(value, list) else [value])
    return reverse("search:results") + "?" + current.urlencode()


def chips(reading: parse.Reading, params: QueryDict, names: dict[str, str]) -> list[dict[str, Any]]:
    """Строка «понято как»: вид ответа, показатели, места, год — с заменой и снятием."""
    from apps.warehouse.queries import featured_set

    by_key = featured_set().by_key()
    found: list[dict[str, Any]] = []
    if reading.kind in KIND_LABELS:
        options = []
        if reading.series and reading.kind in (parse.RANK, parse.VALUE, parse.TREND):
            for kind in (parse.RANK, parse.VALUE, parse.TREND):
                if kind == reading.kind or (kind == parse.VALUE and not reading.places):
                    continue
                options.append({"label": KIND_LABELS[kind], "href": _link(params, kind=kind)})
        found.append({"role": "kind", "label": KIND_LABELS[reading.kind], "options": options})
    for key in reading.series:
        item = by_key.get(key)
        if item is None:
            continue
        others = [alt for alt in reading.alternatives if alt not in reading.series][:2]
        found.append(
            {
                "role": "series",
                "label": item.short_title,
                "options": [
                    {
                        "label": by_key[alt].short_title,
                        "href": _link(
                            params, series=[alt if k == key else k for k in reading.series]
                        ),
                    }
                    for alt in others
                    if alt in by_key
                ],
            }
        )
    codes = reading.codes
    for code in codes:
        found.append(
            {
                "role": "place",
                "label": names.get(code, code),
                "remove": _link(params, region=[c for c in codes if c != code] or [""]),
            }
        )
    if reading.year or reading.duration:
        label = str(reading.year or "")
        if reading.first_year:
            label = f"{reading.first_year}–{reading.year}"
        elif reading.month:
            label = (
                f"{reading.day or 1:02d}.{reading.month:02d}.{reading.year}"
                if reading.day
                else f"{reading.month:02d}.{reading.year}"
            )
        elif reading.duration:
            label = _("Число лет — %(count)d") % {"count": reading.duration}
        found.append({"role": "year", "label": label, "remove": _link(params, year="")})
    return found


class SearchView(BreadcrumbMixin, TemplateView):
    """Страница результатов: ответ, показатели, регионы, термины, страницы."""

    template_name = "search/results.html"

    def get_crumbs(self) -> tuple[Crumb, ...]:
        """Путь к странице."""
        return (Crumb(title=_("Поиск")),)

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Разобрать запрос, собрать ответ и группы результатов."""
        from apps.catalog.models import Series, Territory

        context = super().get_context_data(**kwargs)
        query = _query(self.request)
        context["page_title"] = _("Поиск")
        context["query"] = query
        if len(query) < MIN_QUERY_LENGTH:
            context["examples"] = EXAMPLES
            return context
        reading = refine(
            parse.parse(query, use_correction=self.request.GET.get("original") != "1"),
            self.request.GET,
        )
        answer = answers.build(reading, _home_code(self.request))
        missing = answer if answer and answer.get("missing") else None
        invalid_date = bool(answer and answer.get("invalid_date"))
        if missing or invalid_date:
            answer = None
        groups = results.collect(reading)
        if answer is not None:
            # Места запроса уже в ответе и в строке «понято как»: группа их только повторила бы.
            groups["regions"] = []
        if answer and reading.kind in (parse.METHOD, parse.DEFINE):
            group = "pages" if reading.kind == parse.METHOD else "terms"
            groups[group] = [row for row in groups[group] if row["href"] != answer["link"]]
        codes = [code for place in reading.places for code in place.codes]
        names = {row.code: row.name for row in Territory.objects.filter(code__in=codes)}
        place_options = [
            {
                "label": names.get(code, code),
                "href": _link(
                    self.request.GET,
                    region=None,
                    place=[
                        value
                        for value in self.request.GET.getlist("place")
                        if not value.startswith(f"{index}:")
                    ]
                    + [f"{index}:{code}"],
                ),
            }
            for index, place in enumerate(reading.places)
            if len(place.codes) > 1
            for code in place.codes
        ]
        series_options = [
            {
                "label": row.full_title,
                "href": _link(self.request.GET, series=row.key),
            }
            for row in Series.objects.filter(key__in=reading.choices).select_related("indicator")
        ]
        fallback = (
            {
                "year": missing["alternative"],
                "href": _link(self.request.GET, year=missing["alternative"], kind=reading.kind),
            }
            if missing and missing["alternative"] is not None
            else None
        )
        found = answer is not None or any(groups.values())
        context.update(
            reading=reading,
            answer=answer,
            missing=missing,
            fallback=fallback,
            place_options=place_options,
            series_options=series_options,
            invalid_date=invalid_date,
            original_url=_link(self.request.GET, original="1") if reading.corrected else "",
            groups=groups,
            chips=chips(reading, self.request.GET, names) if answer else [],
            found=found,
            examples=() if found else EXAMPLES,
        )
        # «Почему…» и вопросы без одного показателя остаются без ответа по замыслу — это
        # не промах словаря.
        if (
            answer is None
            and not missing
            and not place_options
            and not series_options
            and not invalid_date
            and not reading.unrelated
            and not reading.why
            and not reading.composite
            and "series" not in self.request.GET
            and allow(self.request, "search-miss", limit=MISSES_PER_HOUR, window=3600)
        ):
            SearchMiss.record(query, get_language() or "")
        return context


def suggest(request: HttpRequest) -> HttpResponse:
    """Подсказки быстрого перехода по мере ввода: первой — страница результатов."""
    query = _query(request)
    if request.GET.get("territories") == "1":
        from apps.search.correction import repair
        from apps.search.places import find_places
        from apps.search.text import words

        places = find_places(words(repair(query))) if len(query) >= MIN_QUERY_LENGTH else []
        return render(
            request,
            "search/_territory_matches.html",
            {"query": query, "codes": [code for place in places for code in place.codes]},
        )
    context: dict[str, Any] = {"query": query}
    if len(query) >= MIN_QUERY_LENGTH:
        reading = parse.parse(query, autocomplete=True)
        groups = results.collect(reading)
        context.update(
            reading=reading,
            kind_label=KIND_LABELS.get(reading.kind, ""),
            groups={name: rows[:SUGGEST_LIMIT] for name, rows in groups.items()},
            results_url=reverse("search:results") + "?" + urlencode({"q": query}),
        )
        # Поле «Показателей» отбирает плитки тем же разбором, что и поиск.
        if request.GET.get("filter"):
            context["keys"] = results.featured_keys(reading)
    return render(request, "search/_suggest.html", context)
