"""
Шаг «Что в таблице»: распознавание выбранной таблицы с решениями человека из рецепта,
перечни для вопросов и запись ответов обратно в рецепт.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from django.db import transaction
from django.utils.translation import get_language
from django.utils.translation import gettext as _

from . import jobs, matching, naming, recognize, tables
from .models import DatasetVersion, TerritoryLabel

NOT_TERRITORY = recognize.NOT_TERRITORY


@dataclass(frozen=True, slots=True)
class Choice:
    """Вариант выбора территории."""

    code: str
    name: str


def recognition_of(version: DatasetVersion, user: Any = None) -> recognize.Recognition:
    """Распознать таблицу версии с решениями человека и его запомненными подписями."""
    return load_and_recognize(version, user)[1]


def load_and_recognize(
    version: DatasetVersion, user: Any = None
) -> tuple[tables.Loaded, recognize.Recognition]:
    """Прочитанная таблица версии и её распознавание."""
    table = jobs.table_of(version)
    path = version.directory / version.recipe["file"]
    profile = version.report.get("profile") if tables.is_large(path, table) else None
    loaded = tables.load(path, table, profile)
    result = recognize.recognize(
        loaded,
        table,
        version.recipe,
        file_name=version.file_name,
        remembered=remembered_labels(user),
    )
    return loaded, result


def year_note(year: int | None, period: str, source: str, text: str) -> str:
    """
    Откуда взят год таблицы без столбца с годом — словами, для шагов «Что в таблице»
    и «Проверка»: «Год 2023 и период «I квартал» взяты из имени листа «2023г - 1 квартал»».
    """
    if not year or not source:
        return ""
    where = {
        recognize.YEAR_FROM_COLUMNS: _("из шапки соседних столбцов"),
        recognize.YEAR_FROM_TITLE: _("из заголовка таблицы «%(text)s»"),
        recognize.YEAR_FROM_HEADER: _("из шапки таблицы «%(text)s»"),
        recognize.YEAR_FROM_CAPTION: _("из подписи таблицы «%(text)s»"),
        recognize.YEAR_FROM_SHEET: _("из имени листа «%(text)s»"),
        recognize.YEAR_FROM_FILE: _("из имени файла «%(text)s»"),
    }[source] % {"text": text}
    named = naming.period_text(period) if period else ""
    if named:
        return _("Год %(year)s и период «%(period)s» взяты %(where)s.") % {
            "year": year,
            "period": named,
            "where": where,
        }
    return _("Год %(year)s взят %(where)s.") % {"year": year, "where": where}


def remembered_labels(user: Any) -> dict[str, str]:
    """Запомненные сопоставления учётной записи: ключ подписи → код."""
    if user is None or not getattr(user, "is_authenticated", False):
        return {}
    return dict(
        TerritoryLabel.objects.filter(owner=user).values_list("label_key", "territory_code")
    )


def unresolved(result: recognize.Recognition) -> list[tuple[str, matching.Match, int]]:
    """Подписи, о которых нужно спросить: не узнаны, неоднозначны, похожи на город."""
    if result.territories is None:
        return []
    found = []
    for label, count in result.labels.items():
        match = result.territories.matches[label]
        # Номер столбца, сноска и «Всего» без названия — не вопрос: территорией они не бывают.
        if match.rule in {"chosen", *matching.QUIET_RULES}:
            continue
        if match.kind in {matching.ASK, matching.NONE, matching.MUNICIPAL}:
            found.append((label, match, count))
    return sorted(found, key=lambda item: (-item[2], item[0]))


def outside(result: recognize.Recognition) -> list[tuple[str, matching.Match]]:
    """Строки вне справочника: хранятся в наборе, на карту не попадают."""
    if result.territories is None:
        return []
    return sorted(
        (label, match)
        for label, match in result.territories.matches.items()
        if match.kind == matching.OUTSIDE and label in result.labels
    )


def territory_choices() -> list[tuple[str, list[Choice]]]:
    """Территории справочника для выбора: страна, округа, субъекты по округам."""
    reference = matching._reference()
    field = "name_en" if get_language() == "en" else "name_ru"
    districts = {record["code"]: record[field] for record in reference["federal_districts"]}
    groups: list[tuple[str, list[Choice]]] = [
        ("", [Choice(reference["country"]["code"], reference["country"][field])]),
        ("", [Choice(code, name) for code, name in districts.items()]),
    ]
    for code, name in districts.items():
        members = [
            Choice(record["code"], record[field])
            for record in reference["regions"]
            if record.get("district") == code
        ]
        members += [
            Choice(record["code"], record[field])
            for record in reference["aggregates"]
            if record.get("district") == code
        ]
        groups.append((name, sorted(members, key=lambda item: item.name)))
    return groups


def save_answers(
    version: DatasetVersion,
    result: recognize.Recognition,
    answers: Mapping[str, Any],
    user: Any = None,
) -> None:
    """
    Записать ответы человека в рецепт версии.

    ``answers``: ``roles`` (номер столбца → роль), ``year``, ``repeats`` (что в повторах
    регионов), ``slices`` (номер → значения),
    ``territories`` и ``nested`` (подпись → код, «outside» или «none»), ``remember``.
    Рядом — шапки столбцов, догадки распознавателя и подписи, о которых спрашивали: новая
    версия файла переносит по шапке роли, выбранные человеком, и спрашивает только о новом
    (``renew``).
    """
    recipe = dict(version.recipe)
    roles = {str(column.index): column.role for column in result.columns}
    for index, role in (answers.get("roles") or {}).items():
        if str(index) in roles and role in recognize.ROLES:
            roles[str(index)] = role
    recipe["roles"] = roles
    recipe["headers"] = {str(column.index): column.header for column in result.columns}
    # Роль, совпадающая с догадкой, — вывод из данных этого файла, а не решение человека.
    recipe["guessed"] = {str(column.index): column.guessed for column in result.columns}
    recipe["form"] = result.form
    year = answers.get("year")
    recipe["year"] = int(year) if year else None
    repeats = answers.get("repeats")
    if repeats in recognize.REPEATS_ANSWERS:
        recipe["repeats"] = repeats
    slices = {
        str(index): [
            value
            for value in values
            if value in result.slices.get(int(index), {}).get("values", {})
        ]
        for index, values in (answers.get("slices") or {}).items()
    }
    # Отбор, совпадающий с отбором по умолчанию, не хранится: новые значения разреза
    # в следующей версии файла не пропадут молча.
    recipe["slices"] = {
        index: values
        for index, values in slices.items()
        if values and sorted(values) != sorted(result.slices.get(int(index), {}).get("default", []))
    }
    valid = _valid_codes() | {matching.OUTSIDE, NOT_TERRITORY}
    choices = {
        label: code
        for label, code in (answers.get("territories") or {}).items()
        if label in result.labels and code in valid
    }
    recipe["territories"] = {**(recipe.get("territories") or {}), **choices}
    questions = (
        result.territories.nested + result.territories.answered_nested if result.territories else []
    )
    nested = {
        question.label: code
        for question in questions
        + (result.territories.inferred_nested if result.territories else [])
        if (code := (answers.get("nested") or {}).get(question.label))
        in {question.total_code, question.alone_code, NOT_TERRITORY}
    }
    recipe["nested"] = {q.label: q.choice for q in questions if q.choice} | nested
    if nested:
        recipe["nested_confirmed"] = sorted(
            (set(recipe.get("nested_confirmed") or []) | nested.keys()) & recipe["nested"].keys()
        )
    seen = recipe.get("seen") or {}
    recipe["seen"] = {
        "labels": sorted(
            {*seen.get("labels", []), *(label for label, _match, _count in unresolved(result))}
        ),
        "nested": sorted(
            {
                *seen.get("nested", []),
                *(item.label for item in (result.territories.nested if result.territories else [])),
            }
        ),
    }
    # Описание сохранено заново: отказ прежнего извлечения не мешает попробовать снова;
    # само извлечение устаревает, только если рецепт изменился (отпечаток).
    report = {key: value for key, value in version.report.items() if not key.startswith("extract_")}
    with transaction.atomic():
        version.recipe = recipe
        version.report = report
        if version.state != DatasetVersion.State.BUILT:
            version.state = DatasetVersion.State.DESCRIBED
        version.save(update_fields=["recipe", "report", "state", "updated_at"])
        if answers.get("remember") and user is not None and user.is_authenticated:
            sorter = matching.matcher()
            for label, code in choices.items():
                if code == NOT_TERRITORY:
                    continue
                TerritoryLabel.objects.update_or_create(
                    owner=user, label_key=sorter.key(label)[:300], defaults={"territory_code": code}
                )


def _valid_codes() -> set[str]:
    reference = matching._reference()
    records = [
        reference["country"],
        *reference["federal_districts"],
        *reference["regions"],
        *reference["aggregates"],
    ]
    return {record["code"] for record in records}
