"""
Ряды наборов для представлений: ``UserSeries`` со свойствами ``Series``, которые читают
холст, документы и «Сохранённое», и перечни рядов для выбора.

Доступ проверяет слой рядов (``apps.warehouse.routing``): чужой ряд здесь не находится.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from django.db.models import F
from django.http import HttpRequest
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.dateformat import format as date_format
from django.utils.translation import gettext

from apps.warehouse import routing
from apps.warehouse.queries import FeaturedSeries

from . import indicators, naming, semantics
from .models import Dataset, DatasetSeries, DatasetVersion

ABSOLUTE_KIND = "absolute"
RELATIVE_KIND = "rate"
# Субъектов меньше этого: неравенство и пространственный анализ по набору не считаются.
FEW_REGIONS = semantics.FEW_REGIONS
# Пересчёты на жителей — в порядке предпочтения для замены суммы.
PER_CAPITA = (
    DatasetSeries.Derived.PER_1.value,
    DatasetSeries.Derived.PER_100000.value,
    DatasetSeries.Derived.PER_10000.value,
    DatasetSeries.Derived.PER_1000.value,
)


@dataclass(frozen=True, slots=True)
class _Section:
    name: str


@dataclass(frozen=True, slots=True)
class _Indicator:
    name: str
    name_ru: str
    name_en: str
    section: _Section
    slug: str = ""


@dataclass(frozen=True, slots=True)
class _Unit:
    short_name: str
    name: str
    kind: str


class UserSeries:
    """Ряд набора пользователя в роли ``Series``: ключ, названия, единица, направленность."""

    is_user = True
    pk = None

    def __init__(self, record: DatasetSeries, dataset: Dataset) -> None:
        self.record = record
        self.dataset = dataset
        self.key = f"{routing.USER_PREFIX}{dataset.code}:{record.code}"
        self.polarity = record.polarity
        self.has_subsection = bool(naming.subsection(record.slices, record.period))
        self.indicator = _Indicator(
            name=record.title,
            name_ru=record.title,
            name_en=record.title,
            section=_Section(name=gettext("Свои данные · %(title)s") % {"title": dataset.title}),
        )
        self.unit = _Unit(
            short_name=record.unit,
            name=record.unit,
            kind=ABSOLUTE_KIND if self.is_sum else RELATIVE_KIND,
        )

    def __eq__(self, other: object) -> bool:
        return isinstance(other, UserSeries) and other.key == self.key

    def __hash__(self) -> int:
        return hash(self.key)

    def __str__(self) -> str:
        return self.full_title

    @property
    def is_sum(self) -> bool:
        """Складывается по регионам: поток, запас или сумма."""
        return semantics.is_additive(self.record.kind)

    @property
    def described(self) -> dict[str, Any]:
        """Описание показателя ряда в рецепте версии; у формулы и без описания — пусто."""
        answers = self.record.version.recipe.get("indicators") or {}
        found = answers.get(self.record.indicator)
        return found if isinstance(found, dict) else {}

    @property
    def value_type(self) -> str:
        """Тип величины: выбранный человеком, у пересчёта — по пересчёту, иначе уточнённый вид."""
        record = self.record
        return semantics.series_type(
            record.kind,
            derived=record.derived,
            name=record.indicator,
            unit=record.unit,
            chosen=str(self.described.get("type") or ""),
        )

    @property
    def base(self) -> str:
        """Основа сравнения регионов: из описания, иначе по названию."""
        base = self.described.get("base")
        return str(base) if base in semantics.BASES else semantics.guess_base(self.record.indicator)

    def value(self, parts: int = 0) -> semantics.Value:
        """Что о ряде нужно таблице правил."""
        record = self.record
        years = (
            record.last_year - record.first_year + 1
            if record.first_year is not None and record.last_year is not None
            else 0
        )
        return semantics.Value(
            type=self.value_type,
            base=self.base,
            is_rubles=semantics.is_rubles(record.title, record.unit),
            fixed_prices=record.derived == DatasetSeries.Derived.REAL
            or semantics.fixed_prices(record.indicator, record.title, record.unit),
            is_currency=semantics.is_currency(record.title, record.unit),
            monthly=semantics.is_monthly(f"{record.indicator} {record.title}", record.unit),
            years=years,
            regions=record.regions_count,
            parts=parts,
            is_user=True,
        )

    @property
    def name(self) -> str:
        """Уточнение ряда: разрезы и период года на языке страницы."""
        return naming.subsection(self.record.slices, self.record.period)

    @property
    def name_ru(self) -> str:
        with translation.override("ru"):
            return self.name

    @property
    def full_title(self) -> str:
        """Полное название ряда на языке страницы."""
        return naming.full_title(self.record.title, self.record.slices, self.record.period)

    @property
    def full_title_ru(self) -> str:
        with translation.override("ru"):
            return self.full_title

    @property
    def is_own(self) -> bool:
        """Ряд своей таблицы, а не открытой закрытой ссылкой."""
        from .scope import owns

        return owns(self.dataset)

    @property
    def privacy(self) -> str:
        """Кто видит таблицу ряда — словами для подписи холста."""
        from .templatetags.userdata import visibility

        return visibility(self.dataset)

    @property
    def is_unnormalised(self) -> bool:
        """Сумма по региону: на карте крупные регионы выделяются размером."""
        return self.is_sum

    @property
    def breaks(self) -> list[dict[str, Any]]:
        """Смена методики, отмеченная в описании показателя: год и пояснение."""
        version = self.record.version
        years = version.report.get("build", {}).get("reference_breaks", {}).get(self.record.code)
        if years:
            return [
                {"year": year, "note": gettext("Смена базы сравнения или методики исходного ряда.")}
                for year in years
            ]
        return indicators.breaks_of(version.recipe, self.record.indicator)

    def per_capita(self) -> UserSeries | None:
        """Пересчёт суммы на жителей из того же набора — для сравнения регионов."""
        if not self.is_sum:
            return None
        found = {
            record.derived: record
            for record in DatasetSeries.objects.filter(
                version_id=self.record.version_id,
                base_code=self.record.code,
                derived__in=PER_CAPITA,
            )
        }
        for derived in PER_CAPITA:
            if derived in found and found[derived].values_count:
                return UserSeries(found[derived], self.dataset)
        return None

    @property
    def dataset_url(self) -> str:
        """Страница набора."""
        return reverse("userdata:dataset", kwargs={"public_id": self.dataset.public_id})

    @property
    def detail_url(self) -> str:
        """Страница набора с этим рядом, выбранным в перечне показателей."""
        return f"{self.dataset_url}?show={self.record.code}#dataset-detail"

    def publisher(self) -> str:
        """Чьи данные: источник, названный при загрузке, или «таблица пользователя»."""
        return self.dataset.source_title or gettext("таблица пользователя")

    def source_line(self) -> str:
        """Реквизит источника: «Данные: …, загружены пользователем»."""
        return source_line(self.dataset)

    def describe(self) -> FeaturedSeries:
        """Описание ряда для выводов, как у рядов склада вне основного набора."""
        with translation.override("ru"):
            title_ru = self.full_title
        with translation.override("en"):
            title_en = self.full_title
        return FeaturedSeries(
            key=self.key,
            short_title_ru=title_ru,
            short_title_en=title_en,
            unit_label_ru=self.record.unit,
            unit_label_en=self.record.unit,
            polarity=self.record.polarity,
            theme="",
            precision=self.record.precision,
            order=self.record.order,
            absolute=self.is_sum,
        )


def user_series(key: str) -> UserSeries | None:
    """Ряд набора по ключу, если набор доступен тому, кто спрашивает."""
    if not routing.is_user_key(key) or routing.source_of(key) is None:
        return None
    code = routing.dataset_code(key)
    series_code = key.rsplit(":", 1)[-1]
    record = (
        DatasetSeries.objects.select_related("version__dataset")
        .filter(version__dataset__code=code, code=series_code)
        .filter(version__dataset__current_version=F("version"))
        .first()
    )
    if record is None:
        return None
    return UserSeries(record, record.version.dataset)


def user_series_many(keys: Iterable[str]) -> dict[str, UserSeries]:
    """Ряды наборов по ключам — только доступные тому, кто спрашивает."""
    wanted: dict[str, set[str]] = {}
    for key in keys:
        if routing.is_user_key(key) and routing.source_of(key) is not None:
            wanted.setdefault(routing.dataset_code(key), set()).add(key.rsplit(":", 1)[-1])
    if not wanted:
        return {}
    records = (
        DatasetSeries.objects.select_related("version__dataset")
        .filter(version__dataset__code__in=list(wanted))
        .filter(version__dataset__current_version=F("version"))
    )
    found: dict[str, UserSeries] = {}
    for record in records:
        dataset = record.version.dataset
        if record.code in wanted.get(dataset.code, set()):
            item = UserSeries(record, dataset)
            found[item.key] = item
    return found


def series_of(version: DatasetVersion) -> list[UserSeries]:
    """Ряды собранной версии в порядке набора."""
    dataset = version.dataset
    return [UserSeries(record, dataset) for record in version.series.order_by("order")]


def group_title(dataset: Dataset) -> str:
    """Название группы перечня выбора для рядов набора."""
    return gettext("Мои таблицы: %(title)s") % {"title": dataset.title}


def option_item(item: UserSeries) -> dict[str, Any]:
    """Запись перечня выбора для ряда набора — как у рядов склада."""
    from .templatetags.userdata import source_lang

    return {
        "key": item.key,
        "title": item.full_title,
        "subsection": "",
        "unnormalised": item.is_unnormalised,
        "search": item.dataset.title,
        "group_title": group_title(item.dataset),
        # Подписи таблицы — как есть: на английской странице кириллица помечается.
        "lang": source_lang(item.full_title),
        # Показатель и его часть (разрезы, период) порознь: в перечне расчёта части одного
        # показателя стоят под ним, как в панели «Мои таблицы». Единица и годы — строкой ниже.
        "name": item.record.title,
        "detail": naming.subsection(item.record.slices, item.record.period),
        "unit": item.record.unit,
        "first_year": item.record.first_year,
        "last_year": item.record.last_year,
    }


def twin_notes(datasets: Iterable[Dataset]) -> dict[int, str]:
    """
    Пометка у таблиц с одинаковым названием — когда загружена: иначе в перечне их не
    различить. Загруженные в один день различает и время.
    """
    by_title: dict[str, list[Dataset]] = defaultdict(list)
    for dataset in datasets:
        by_title[" ".join(dataset.title.casefold().split())].append(dataset)
    notes: dict[int, str] = {}
    for same in by_title.values():
        if len(same) < 2:  # noqa: PLR2004 — пометка нужна только двойникам
            continue
        days = Counter(timezone.localtime(item.created_at).date() for item in same)
        for item in same:
            moment = timezone.localtime(item.created_at)
            shown = date_format(moment, "d.m.Y" if days[moment.date()] == 1 else "d.m.Y H:i")
            notes[item.pk] = gettext("загружена %(date)s") % {"date": shown}
    return notes


def option_groups(datasets: list[Dataset]) -> list[dict[str, Any]]:
    """Группы перечня выбора ряда: по набору на группу, ряды — в порядке набора."""
    groups = []
    notes = twin_notes(datasets)
    for dataset in datasets:
        version = dataset.current_version
        if version is None or version.state != DatasetVersion.State.BUILT:
            continue
        items = [option_item(item) for item in series_of(version)]
        if items:
            # «table» — название таблицы без «Мои таблицы:»: в перечне расчёта таблицы и так свои.
            groups.append(
                {
                    "title": group_title(dataset),
                    "table": dataset.title,
                    "note": notes.get(dataset.pk, ""),
                    "items": items,
                }
            )
    return groups


def own_option_groups(request: HttpRequest | None) -> list[dict[str, Any]]:
    """Группы рядов своих таблиц того, кто открыл страницу."""
    if request is None:
        return []
    from .access import owned

    datasets = owned(request).filter(state=Dataset.State.READY).select_related("current_version")
    return option_groups(list(datasets))


def chosen_option_groups(keys: Iterable[str]) -> list[dict[str, Any]]:
    """
    Выбранные ряды своих таблиц одной группой — для перечней сайта: свои ряды живут
    в лаборатории, на страницах сайта видны только уже открытые.
    """
    items = selected_options(keys)
    return [{"title": gettext("Свои данные"), "items": items}] if items else []


def selected_options(keys: Iterable[str]) -> list[dict[str, Any]]:
    """Записи перечня для отмеченных рядов таблиц — в порядке ключей."""
    ordered = [key for key in keys if routing.is_user_key(key)]
    found = user_series_many(ordered)
    return [option_item(found[key]) for key in dict.fromkeys(ordered) if key in found]


def source_line(dataset: Dataset) -> str:
    """
    Реквизит источника набора для документов и ссылок на расчёт: без адреса и имени сайта;
    пометка «загружены пользователем» — по условиям использования.
    """
    source = dataset.source_title or gettext("таблица пользователя")
    return gettext("Данные: %(source)s, загружены пользователем.") % {"source": source}


def detail_url(series: Any) -> str:
    """Страница о ряде: показателя склада или набора пользователя."""
    if getattr(series, "is_user", False):
        return str(series.detail_url)
    url = reverse("catalog:series-detail", kwargs={"slug": series.indicator.slug})
    return f"{url}?series={series.key}"
