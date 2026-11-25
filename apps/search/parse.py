"""
Разбор запроса по правилам: место — справочником территорий, признаки — шаблонами,
показатель — указателем BM25, вид ответа — по найденному. Языковой модели нет.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from functools import lru_cache

from apps.search.correction import correct
from apps.search.index import (
    SERIES_FIELDS,
    TYPO_WEIGHT,
    Hit,
    catalog_index,
    glossary_index,
    methodology_index,
    series_index,
    synonyms,
)
from apps.search.periods import calendar_period
from apps.search.places import COUNTRY_CODE, Place, find_places
from apps.search.text import STOP_WORDS, normalize, one_typo, stem, stems, words

# Виды ответа.
RANK = "rank"
VALUE = "value"
COMPARE = "compare"
TREND = "trend"
RELATION = "relation"
REGION = "region"
DEFINE = "define"
METHOD = "method"
NONE = "none"

# Наименьшая оценка показателя.
MIN_SCORE = 1.0
# Служебное слово с опечаткой («регоинов») узнаётся от этой длины.
STOP_TYPO_MIN = 6
# Сколько показателей предлагать на выбор («понято как … или …»).
ALTERNATIVES = 3
# Два показателя связи, два места сравнения.
PAIR = 2

# Признаки по полному тексту запроса.
_WHY = re.compile(r"\b(почему|зачем|отчего|why)\b")
_METHOD = re.compile(
    r"\bкак\s+(?:\w+\s+)?(?:счита|рассчитыва|вычисля|пересчитыва|определя|измеря)\w*"
    r"|\bметодик\w*|\bформул\w*"
    r"|\bhow\s+(?:is|are|do|does)\b.*\b(?:calculat|comput|measur|deriv)\w*|\bmethodolog\w*"
)
_DEFINE = re.compile(
    r"\bчто\s+(?:такое|значит|означает)\b|\bопределени\w*"
    r"|\bwhat\s+(?:is|are|does)\b|\bmeaning\b|\bdefin\w*"
)
_RELATION = re.compile(r"\b(?:связ|завис|корреляц|влия|relat|correlat|depend|affect)\w*")
_TREND = re.compile(
    r"\bкак\s+(?:\w+\s+)?(?:менял|изменял|изменил|поменял|рос|росл|растут|падал|снижал|увеличивал|сокращал)\w*"
    r"|\bдинамик\w*|\bизменени\w*|\bтренд\w*|\bпо\s+годам\b|\bза\s+\d{1,2}\s+(?:лет|год\w*)"
    r"|\bhow\s+(?:has|have|did)\b.*\b(?:chang|grow|grew|fall|fell|evolv)\w*|\btrends?\b"
    r"|\bover\s+time\b|\bchanged\b"
)
_YEAR_PATTERN = r"(?:18|19|20|21)[0-9]{2}"
_YEAR = re.compile(rf"\b({_YEAR_PATTERN})\b")
_PLACE_RANK = re.compile(r"\b(?:на\s+каком\s+месте|какое\s+место|what\s+rank)\b")
_TWO_YEARS = re.compile(rf"\b({_YEAR_PATTERN})\s+(?:и|and|vs)\s+({_YEAR_PATTERN})\b")
_REGION_NUMBER = re.compile(r"\b(?:\d{2,3}\s+регион\b|регион\s+(?:№\s*)?\d{2,3}\b)")
_COUNTRY = re.compile(r"\b(?:россия|россии|рф|russia|russian federation)\b")
_REGIONAL = re.compile(r"\b(?:регион\w*|субъект\w*|regions?|oblasts?)\b")
_FOREIGN = re.compile(
    r"\b(?:билет\w*|рейс\w*|погод\w*|прогноз\s+погоды|flights?|tickets?|weather|"
    r"избирательн\w*|выборы|выборов|election\w*)\b"
)
_CITY = re.compile(r"\b(?:город(?:а|е)?|city\s+of)\b")
_TAX = re.compile(r"\b(?:ндфл|ндлф|налог\w*\s+на\s+доход\w*\s+физ\w*|personal income tax)\b")
_PER_CAPITA = re.compile(
    r"\b(?:на\s+(?:одного\s+)?(?:жителя|человека|душу)|per (?:capita|resident|person))\b"
)
_WITHHELD = re.compile(r"\b(?:удерж\w*|сумм\w*|withheld|withholding|total)\b")
_TAX_OTHER = re.compile(r"\b(?:бюджет\w*|поступлен\w*|продаж\w*|калькулятор\w*|receipts?|budget)\b")
_TAX_SERIES = "RL_NDFL_WITHHELD:00"
_TAX_PC = "RL_NDFL_WITHHELD_PC:00"
_HOME_PRICE = re.compile(r"\b(?:цен[аыу]|стоимост\w*|дешевл\w*|дороже|how much|prices?|cheaper)\b")
_HOME = re.compile(r"\b(?:жиль\w*|квартир\w*|housing|apartments?)\b")
_MARKET = re.compile(r"\b(?:первич\w*|вторич\w*|новостро\w*|resale|new builds?|secondary)\b")
_RENT = re.compile(r"\b(?:аренд\w*|снять|съем\w*|rent\w*)\b")
_BY_SEX = re.compile(r"\b(?:по полу|by sex|by gender)\b")
_UNEMPLOYMENT = re.compile(r"\b(?:безработ\w*|unemployment)\b")
_DEPARTURES = re.compile(r"\b(?:сколько\s+(?:людей|человек)\s+уезжа\w*|число\s+выбыв\w*)\b")
_BALANCE = re.compile(r"\b(?:чем|прирост\w*|сальдо|убыль)\b")
# Срок в годах — «за 10 лет»; «за 2023 год» — это год, а не срок.
_SPAN = re.compile(
    r"\bза\s+(?:последни\w*\s+)?(\d{1,2})\s+(?:лет|год\w*)"
    r"|\b(\d{1,2})\s+(?:years?)\b"
)
# Отрезок лет — «с 2015 по 2023», «2015–2023», «from 2015 to 2023»: вопрос о динамике,
# год ответа — конец отрезка.
_RANGE = re.compile(
    rf"\b(?:с|from)\s+({_YEAR_PATTERN})\s+(?:по|до|to)\s+({_YEAR_PATTERN})\b"
    rf"|\b({_YEAR_PATTERN})\s*[–—-]\s*({_YEAR_PATTERN})\b"
)
# Вопрос без одного показателя: «где лучше жить», «качество жизни», «уровень жизни» — ответа
# одним рядом нет, есть интегральный индекс из нескольких.
_COMPOSITE = re.compile(
    r"\bлучше\s+(?:всего\s+)?жить\b|\bкачеств\w*\s+жизн\w*|\bлучш\w+\s+регион\w*"
    r"|\bуров\w*\s+жизн\w*|\bблагосостояни\w*|\bблагополучи\w*"
    r"|\bbest\s+(?:place|region)s?\s+to\s+live\b|\bquality\s+of\s+life\b"
    r"|\bstandards?\s+of\s+living\b|\bliving\s+standards?\b"
)
# Общие слова: сами по себе показателя не называют — «средняя пенсия» не про средний бизнес,
# «количество туристов» не про уловленные вещества. Основы — как у ``text.stem``.
GENERIC = frozenset(
    {
        "количеств",
        "числ",
        "средн",
        "уровен",
        "дол",
        "показател",
        "значен",
        "данн",
        "статистик",
        # «сколько стоит» — не про стоимость набора товаров.
        "сто",
        "общ",
    }
)
# Слова, которые сами показателя не называют, но и опустить их нельзя: «Единый реестр» — не
# «Единая Россия», а площадь бывает жилая, посевная, застройки.
QUALIFIERS = frozenset({"един", "площад"})
# Слова о виде ответа, а не о показателе: «таблица», «росстат», «официальные данные». Остальные
# содержательные слова запроса должны найтись в показателе — иначе вопрос не о нём:
# «плотность населения» не о численности, «пособие по безработице» не об уровне безработицы,
# «население Китая» не о регионах России.
NOISE = GENERIC | frozenset(
    stem(word)
    for word in (
        "таблица",
        "росстат",
        "официальные",
        "список",
        "сайт",
        "информация",
        "сведения",
        "table",
        "rosstat",
        "official",
        "list",
        "data",
        "statistics",
    )
)
# Окончание ключа ряда без разреза.
WHOLE_SERIES = ":00"
# Сколько рядов полного перечня смотреть: непригодные к сравнению не должны вытеснять пригодные.
CATALOG_POOL = 30
# Наименьшая оценка ряда полного перечня: совпадение одним названием раздела ниже.
CATALOG_MIN_SCORE = 5.0

# Слова признаков: в отбор показателя не идут.
_MARKER_WORD = re.compile(
    r"^(?:почему|зачем|отчего|why|как|how|что|такое|значит|означает|what|meaning|"
    r"определени\w*|defin\w*|методик\w*|methodolog\w*|формул\w*|"
    r"счита\w*|рассчитыва\w*|вычисля\w*|пересчитыва\w*|определя\w*|измеря\w*|"
    r"calculat\w*|comput\w*|measur\w*|"
    r"связ\w*|завис\w*|корреляц\w*|влия\w*|relat\w*|correlat\w*|depend\w*|affect\w*|"
    r"сравн\w*|против|vs|versus|compar\w*|"
    r"менял\w*|изменял\w*|изменил\w*|поменял\w*|изменени\w*|динамик\w*|тренд\w*|trends?|changed?|over|time|"
    r"росл\w*|рос|падал\w*|снижал\w*|увеличивал\w*|сокращал\w*|"
    r"has|have|did|grow|grew|fall|fell|evolv\w*|кто|"
    # «На каком месте», «какое место», «позиция», «рейтинг» — о месте региона, не о показателе
    # («места в детских садах» — во множественном числе — остаются словами показателя).
    r"место|месте|местом|позици\w*|рейтинг\w*|топ|rank\w*|position|"
    # Степень: «самая высокая зарплата», «крупнейшие», «лидеры» — рейтинг покажет обе стороны.
    # «Дорогой» и «дешёвый» остаются словами показателя: так спрашивают о ценах.
    r"(?:больш|крупн|маленьк|высок|низк|лучш|худш)[аеиоуыя]?[а-я]?[а-я]?|"
    r"крупнейш\w*|наибольш\w*|наименьш\w*|лидер\w*|аутсайдер\w*|антирейтинг\w*|"
    r"быстр\w*|медленн\w*|растет|растут|падает|падают|снижается|снижаются|"
    r"high|higher|low|lower|big|bigger|biggest|large|larger|largest|small|smaller|smallest|"
    r"best|worst|leaders?)$"
)
# Связки, делящие запрос о связи на два показателя.
_CONNECTORS = frozenset({"и", "с", "со", "от", "между", "and", "with", "to", "vs", "против"})


@dataclass(frozen=True, slots=True)
class Reading:
    """Как понят запрос: вид ответа, показатели, места, год, термин или раздел методики."""

    query: str
    kind: str
    series: tuple[str, ...] = ()
    alternatives: tuple[str, ...] = ()
    places: tuple[Place, ...] = ()
    year: int | None = None
    first_year: int | None = None
    duration: int | None = None
    month: int | None = None
    day: int | None = None
    corrected: str = ""
    unrelated: bool = False
    city: bool = False
    unknown_region: bool = False
    departures: bool = False
    choices: tuple[str, ...] = ()
    target: str = ""
    # «Почему…» — ответа в данных нет; найденное показывается как «ближе всего».
    why: bool = False
    content: tuple[str, ...] = field(default=())
    # Показатель найден в полном перечне, а не в основном наборе: без оценки «лучше/хуже».
    catalog: bool = False
    # Вопрос без одного показателя («где лучше жить»): предлагается интегральный индекс.
    composite: bool = False

    @property
    def codes(self) -> list[str]:
        """Коды мест по порядку."""
        return [place.code for place in self.places]


def parse(query: str, *, use_correction: bool = True, autocomplete: bool = False) -> Reading:
    """Разобрать запрос."""
    source = normalize(query.strip())
    text = correct(query.strip(), autocomplete=autocomplete) if use_correction else source
    tokens = words(text)
    stemmed = [stem(token) for token in tokens]
    all_places = tuple(find_places(tokens))
    excluded = {
        place for place in all_places if place.start > 0 and tokens[place.start - 1] == "без"
    }
    places = tuple(place for place in all_places if place not in excluded)
    if not places and not _REGIONAL.search(text) and (country := _COUNTRY.search(text)):
        start = len(words(text[: country.start()]))
        places = (Place((COUNTRY_CODE,), start, start + len(words(country.group()))),)
    calendar = calendar_period(text)
    positions = _content_positions(
        text, tokens, (*all_places, *places), calendar[3] if calendar else ""
    )
    if excluded:
        positions = [
            index for index in positions if index + 1 not in {place.start for place in excluded}
        ]
    content = tuple(stemmed[index] for index in positions)
    hits = _series_hits(content)
    found = _confident(hits, content)
    catalog = False
    alias = _exact_aliases().get(frozenset(content), ())
    if len(alias) == 1 and (
        alias[0] in series_index().weights or alias[0] in catalog_index().weights
    ):
        found, catalog = alias, alias[0] not in series_index().weights
    elif (not found or _only_official_title(found[0], content)) and not _COMPOSITE.search(text):
        # Основной набор молчит или совпал только длинным официальным названием, где слова
        # запроса второстепенны, — смотрим полный перечень, где название ряда главное.
        closer = _catalog_series(content, skip=found)
        if closer:
            found, catalog = closer, True
    span = _RANGE.search(text)
    year = _YEAR.search(text)
    duration = _SPAN.search(text)
    bounds = [int(part) for part in span.groups() if part] if span else []
    if not bounds and (years := _TWO_YEARS.search(text)):
        bounds = sorted(map(int, years.groups()))
    reading = Reading(
        query=query,
        kind=NONE,
        series=found,
        alternatives=tuple(hit.key for hit in hits[:ALTERNATIVES]) if found and not catalog else (),
        places=places,
        year=calendar[0]
        if calendar
        else bounds[-1]
        if bounds
        else (int(year.group(1)) if year else None),
        first_year=bounds[0] if bounds else None,
        duration=int(duration.group(1) or duration.group(2)) if duration else None,
        month=calendar[1] if calendar else None,
        day=calendar[2] if calendar else None,
        corrected=text if text != source else "",
        content=content,
        catalog=catalog,
    )
    if outside := _scope(reading, source, text):
        return outside
    if special := _special(reading, text, tokens, stemmed, positions):
        return special
    reading = _subject(reading, text)
    return (
        reading
        if reading.choices or reading.unrelated or reading.departures
        else _plain(reading, text)
    )


def _scope(reading: Reading, source: str, text: str) -> Reading | None:
    """Опознать запросы вне охвата данных и нераспознанные коды регионов."""
    if _FOREIGN.search(source) or _FOREIGN.search(text):
        return replace(reading, unrelated=True, series=(), alternatives=())
    if not reading.places and _REGION_NUMBER.search(text):
        return replace(reading, unknown_region=True)
    if _CITY.search(text) and any(
        place.code not in {"RU-MOW", "RU-SPE", "RU-SEV"} for place in reading.places
    ):
        return replace(reading, city=True)
    return None


def _subject(reading: Reading, text: str) -> Reading:
    """Уточнить названный разрез, единицу или статистический показатель."""
    if _TAX.search(text):
        return _tax(reading, text)
    if (
        _HOME.search(text)
        and _HOME_PRICE.search(text)
        and not (_MARKET.search(text) or _RENT.search(text))
    ):
        return replace(
            reading, series=(), alternatives=(), choices=("Y477110380:00", "Y477110379:00")
        )
    if _BY_SEX.search(text) and _UNEMPLOYMENT.search(text):
        return replace(
            reading,
            series=(),
            alternatives=(),
            choices=("Y477020014:9e6ed08f", "Y477020014:57f9437b"),
        )
    if _DEPARTURES.search(text) and not _BALANCE.search(text):
        return replace(reading, departures=True, series=("Y477110197:00",), alternatives=())
    return reading


@lru_cache(maxsize=1)
def _exact_aliases() -> dict[frozenset[str], tuple[str, ...]]:
    """Соответствия целой фразы, если она описывает один показатель."""
    index: dict[frozenset[str], list[str]] = {}
    for key, aliases in synonyms()["series"].items():
        for name in (*aliases.get("ru", ()), *aliases.get("en", ())):
            tokens = frozenset(stems(name))
            if tokens:
                group = index.setdefault(tokens, [])
                if key not in group:
                    group.append(key)
    return {tokens: tuple(keys) for tokens, keys in index.items()}


def _tax(reading: Reading, text: str) -> Reading:
    """Различить удержанную сумму, душевое значение и налоговые поступления."""
    if _TAX_OTHER.search(text):
        return replace(reading, unrelated=True, series=(), alternatives=())
    if _PER_CAPITA.search(text):
        return replace(reading, series=(_TAX_PC,), catalog=False, alternatives=())
    if _WITHHELD.search(text):
        return replace(reading, series=(_TAX_SERIES,), catalog=True, alternatives=())
    return replace(reading, series=(), choices=(_TAX_SERIES, _TAX_PC), alternatives=())


@lru_cache(maxsize=4096)
def _stop_word(token: str) -> bool:
    """Служебное слово, в том числе с одной опечаткой: «регоинов», «боьлше»."""
    if token in STOP_WORDS:
        return True
    return len(token) >= STOP_TYPO_MIN and any(
        one_typo(token, word) for word in STOP_WORDS if len(word) >= STOP_TYPO_MIN
    )


def _content_positions(
    text: str, tokens: list[str], places: tuple[Place, ...], month_name: str
) -> list[int]:
    """Номера содержательных слов: без мест, служебных слов, признаков и чисел."""
    taken = {index for place in places for index in range(place.start, place.end)}
    span = {word for match in _SPAN.finditer(text) for word in words(match.group(0))}
    return [
        index
        for index, token in enumerate(tokens)
        if index not in taken
        and not _stop_word(token)
        and token not in span
        and token != month_name
        and not token.isdigit()
        and not _MARKER_WORD.match(token)
    ]


def _special(
    reading: Reading, text: str, tokens: list[str], stemmed: list[str], positions: list[int]
) -> Reading | None:
    """Вопросы по признаку в тексте: «почему», методика, термин, связь показателей."""
    content = reading.content
    if _WHY.search(text):
        # Причин в данных нет: показывается ближайшее, полного совпадения слов не нужно.
        hits = [hit for hit in _series_hits(content) if hit.matched - NOISE]
        nearest = (hits[0].key,) if hits and hits[0].score >= MIN_SCORE else ()
        return replace(reading, why=True, series=reading.series or nearest)
    if _COMPOSITE.search(text):
        return replace(reading, composite=True, series=(), alternatives=(), catalog=False)
    if _METHOD.search(text):
        target = _best(methodology_index().search(list(content)), content)
        if target:
            return replace(reading, kind=METHOD, target=target, series=(), alternatives=())
    if _DEFINE.search(text):
        # «Что такое коэффициент корреляции»: слово связи здесь — часть термина.
        terms = content + tuple(
            stemmed[index] for index, token in enumerate(tokens) if _RELATION.match(token)
        )
        target = _best(glossary_index().search(list(terms)), terms)
        if target:
            return replace(reading, kind=DEFINE, target=target, series=(), alternatives=())
    if _RELATION.search(text):
        pair = _pair(tokens, stemmed, positions)
        if len(pair) == PAIR:
            return replace(reading, kind=RELATION, series=pair, alternatives=pair)
    return None


def _plain(reading: Reading, text: str) -> Reading:
    """Вид ответа по найденному: два места — сравнение, показатель — рейтинг или значение."""
    if len(reading.places) >= PAIR and (reading.series or not reading.content):
        return replace(reading, kind=COMPARE)
    if reading.series:
        if _PLACE_RANK.search(text):
            return replace(reading, kind=RANK)
        if _TREND.search(text) or reading.first_year or reading.duration:
            return replace(reading, kind=TREND)
        return replace(reading, kind=VALUE if reading.places else RANK)
    if reading.places and not reading.content:
        return replace(reading, kind=REGION)
    # Термин без «что такое»: «разрыв сопоставимости», «медиана».
    target = _best(glossary_index().search(list(reading.content)), reading.content, strict=True)
    return replace(reading, kind=DEFINE, target=target) if target else reading


def feasible(reading: Reading, kind: str | None = None) -> bool:
    """Хватает ли понятого для вида ответа: рейтингу нужен показатель, сравнению — два места."""
    kind = reading.kind if kind is None else kind
    series, places = len(reading.series), len(reading.places)
    needs = {
        RANK: series >= 1,
        VALUE: series >= 1 and places >= 1,
        COMPARE: places >= PAIR,
        TREND: series >= 1,
        RELATION: series >= PAIR,
        REGION: places >= 1,
        DEFINE: bool(reading.target),
        METHOD: bool(reading.target),
    }
    return needs.get(kind, True)


def reconsider(reading: Reading) -> str:
    """Вид ответа после уточнения показателя или мест: динамика остаётся динамикой."""
    if len(reading.series) >= PAIR:
        return RELATION
    if len(reading.places) >= PAIR and (reading.series or not reading.content):
        return COMPARE
    if reading.series and reading.kind == TREND:
        return TREND
    if reading.series:
        return VALUE if reading.places else RANK
    if reading.places:
        return REGION
    return reading.kind if feasible(reading) else NONE


def _series_hits(content: tuple[str, ...]) -> list[Hit]:
    """Показатели основного набора по содержательным словам."""
    if not content:
        return []
    return series_index().search(list(content), limit=ALTERNATIVES * 2)


def _confident(hits: list[Hit], content: tuple[str, ...]) -> tuple[str, ...]:
    """
    Лучший показатель, в котором нашлись все содержательные слова запроса (кроме слов о виде
    ответа), оценённый не случайно и совпавший не одними общими словами.
    """
    needed = set(content) - NOISE
    if not hits or not needed:
        return ()
    for hit in hits:
        # Опечатка снижает оценку на свой вес: на уверенность это не влияет.
        if hit.score < MIN_SCORE * TYPO_WEIGHT:
            break
        if needed <= hit.matched and hit.matched - GENERIC - QUALIFIERS:
            return (hit.key,)
    return ()


def _only_official_title(key: str, content: tuple[str, ...]) -> bool:
    """Все слова запроса нашлись только в полном названии ряда, не в кратком и не в синонимах."""
    weights = series_index().weights.get(key, {})
    return all(weights.get(word, 0.0) < SERIES_FIELDS["question"] for word in content)


def _catalog_series(content: tuple[str, ...], skip: tuple[str, ...] = ()) -> tuple[str, ...]:
    """
    Ряд полного перечня, когда основной набор не нашёлся: только пригодный к сравнению
    регионов и совпавший не одними общими словами. ``skip`` — ряды, которые уже нашлись.
    """
    from apps.catalog.models import Series

    if not content:
        return ()
    hits = catalog_index().search(list(content), CATALOG_POOL)
    ready = set(
        Series.objects.filter(
            key__in=[hit.key for hit in hits], is_analysis_ready=True
        ).values_list("key", flat=True)
    )
    # Совпадение одним названием раздела («Культура, отдых и туризм») оценивается низко —
    # библиотеки не ответ на «туризм».
    strong = [
        hit
        for hit in hits
        if hit.key in ready and hit.key not in skip and hit.score >= CATALOG_MIN_SCORE
    ]
    # Разрез показателя («Прочие выплаты») не отвечает на одно слово: «выплаты» — не он.
    return _confident(
        [hit for hit in strong if hit.key.endswith(WHOLE_SERIES) or len(hit.matched) >= PAIR],
        content,
    )


def _best(hits: list[Hit], content: tuple[str, ...], *, strict: bool = False) -> str:
    """Первый документ указателя; ``strict`` — только если в нём нашлись все слова запроса."""
    if not hits or not content:
        return ""
    top = hits[0]
    needed = len(set(content)) if strict else max(1, len(set(content)) // 2)
    return top.key if len(top.matched) >= needed and top.score >= MIN_SCORE else ""


def _pair(tokens: list[str], stemmed: list[str], positions: list[int]) -> tuple[str, ...]:
    """Два показателя запроса о связи: части до и после связки «и», «с», «от»."""
    connectors = [index for index, token in enumerate(tokens) if token in _CONNECTORS]
    for cut in connectors:
        left = tuple(stemmed[index] for index in positions if index < cut)
        right = tuple(stemmed[index] for index in positions if index > cut)
        first = _confident(_series_hits(left), left)
        second = _confident(_series_hits(right), right)
        if first and second and first != second:
            return first + second
    # Без связки: два лучших показателя с разными словами запроса.
    content = tuple(stemmed[index] for index in positions)
    hits = _series_hits(content)
    if len(hits) >= PAIR and not hits[0].matched & hits[1].matched:
        return (hits[0].key, hits[1].key)
    return ()
