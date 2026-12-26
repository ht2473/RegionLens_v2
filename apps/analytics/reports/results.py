"""Сборка шести отчётов из результатов расчётов страницы."""

from __future__ import annotations

from django.utils.translation import gettext as _

from apps.core.citation import source_reference
from apps.exports.reports.base import ReportDocument, Section, format_value, project_credit
from apps.warehouse.queries import revision_trace

from .common import (
    Context,
    figure,
    inputs,
    integer,
    number,
    region,
    share,
    table,
    text,
    value,
    year,
)
from .dynamics import convergence, inequality
from .figures import bars
from .relationships import correlation, spatial


def index_builder(doc: ReportDocument, c: Context) -> None:
    for key, label in (
        ("normalization", _("Нормирование")),
        ("weighting", _("Веса")),
        ("aggregation", _("Свёртка")),
    ):
        doc.meta.append((label, str(c[key + "_methods"][c[key]])))
    doc.meta.append((_("Минимальное покрытие"), format_value(c["min_coverage"], share("", ""))))
    comparison = c["comparison"]
    scores = c["scores"]
    doc.summary = _(
        "Первое место занимает %(region)s. Индекс — %(score)s. В рейтинге субъектов — %(n)s."
    ) % {"region": scores[0].name, "score": value(scores[0].value, 2), "n": len(scores)}
    section = Section(_("Рейтинг по составному индексу"))
    doc.sections.append(section)
    if c["undirected"]:
        section.paragraphs.append(
            _("Не задана направленность, исключены из индекса")
            + " · "
            + ", ".join(str(x["label"]) for x in c["undirected"])
        )
    if c["other_years"]:
        section.paragraphs.append(
            _(
                "Для части показателей использованы другие годы. Год каждого ряда "
                "указан в исходных данных."
            )
        )
    cols = [
        integer("position", _("Место")),
        region(),
        number("score_value", _("Индекс")),
        integer("covered", _("Показатели")),
    ]
    if comparison:
        section.paragraphs.append(
            _("Вариант для сравнения")
            + " · "
            + str(comparison["normalization"])
            + " · "
            + str(comparison["aggregation"])
        )
        cols.extend(
            [
                integer("other_position", _("Другое место")),
                number("other_value", _("Другой индекс")),
                integer("shift", _("Сдвиг")),
            ]
        )
    figure(
        section,
        bars([(s.name, s.value, value(s.value, 2)) for s in scores[:8]]),
        _("Первые позиции рейтинга"),
    )
    section.tables.append(
        table(
            _("Все позиции"),
            cols,
            (
                dict(
                    r,
                    name=r["score"].name,
                    score_value=r["score"].value,
                    covered=r["score"].covered,
                    other_value=comparison["values"].get(r["score"].code) if comparison else None,
                )
                for r in c["ranking"]
            ),
        )
    )
    section = Section(_("Состав индекса"))
    doc.sections.append(section)
    if c["weights"].note:
        section.paragraphs.append(str(c["weights"].note))
    section.tables.append(
        table(
            _("Направления и веса"),
            [
                text("id", "№", 8),
                text("label", _("Показатель"), 44),
                year(),
                text("direction", _("Лучшее значение"), 18),
                share("weight", _("Вес")),
                text("note", _("Примечание")),
            ],
            (
                {
                    "id": f"P{i + 1}",
                    "label": r["column"]["title"],
                    "year": r["column"]["year"],
                    "direction": _("большее")
                    if r["column"]["polarity"] == "positive"
                    else _("меньшее"),
                    "weight": r["weight"],
                    "note": c["normalized"][i].note,
                }
                for i, r in enumerate(c["weight_rows"])
            ),
        )
    )
    if c["sensitivity"]:
        section.tables.append(
            table(
                _("Чувствительность рейтинга"),
                [
                    text("normalization", _("Нормирование")),
                    text("aggregation", _("Свёртка")),
                    text("leader", _("Лидер")),
                    number("mean_shift", _("Средний сдвиг")),
                    integer("max_shift", _("Максимальный сдвиг")),
                    integer("unchanged", _("Без сдвига")),
                ],
                (dict(r, **r["shift"]) for r in c["sensitivity"]),
            )
        )
    if any(s.contributions for s in scores):
        for start in range(0, len(c["columns"]), 5):
            keys = [f"P{i + 1}" for i in range(start, min(start + 5, len(c["columns"])))]
            section.tables.append(
                table(
                    _("Вклад показателей в баллах"),
                    [region(), *[number(k, k) for k in keys]],
                    (
                        {
                            "name": s.name,
                            **dict(zip(keys, s.contributions[start : start + 5], strict=True)),
                        }
                        for s in scores
                    ),
                )
            )
    doc.sections.append(inputs(c))


def revisions(doc: ReportDocument, c: Context) -> None:
    summary = c["summary"]
    doc.meta.extend(
        [
            (_("Период"), f"{summary['first_year']}–{summary['last_year']}"),
            (_("Источник данных"), source_reference()),
            (_("Крупный пересмотр от"), format_value(c["large_revision"], share("", ""))),
        ]
    )
    doc.summary = _(
        "Пересмотрено наблюдений — %(n)s. Медианный размер пересмотра — %(change)s."
    ) % {
        "n": summary["observations"],
        "change": format_value(summary["median_change"], share("", "")),
    }
    section = Section(_("Все разделы"))
    doc.sections.append(section)
    if c["section_name"]:
        section.paragraphs.append(
            _("Выбранный раздел ограничивает только перечни рядов и примеров.")
            + " "
            + c["section_name"]
        )
    section.paragraphs.append(
        _("Часть расхождений может объясняться сменой единицы измерения между выпусками.")
    )
    count = integer("revision_count", _("Пересмотры"))
    large = integer("large_count", _("Крупные"))
    median = share("median_change", _("Медиана"))
    largest = share("max_change", _("Максимум"))
    section.tables.append(
        table(
            _("Охват"),
            [
                integer("observations", _("Наблюдения")),
                integer("series", _("Ряды")),
                integer("territories", _("Территории")),
                large,
                median,
                share("mean_change", _("Среднее")),
                largest,
            ],
            [summary],
        )
    )
    if c["distribution"]:
        figure(
            section,
            bars([(str(r["label"]), r["count"], str(r["count"])) for r in c["distribution"]]),
            _("Число наблюдений по размеру пересмотра"),
        )
        section.tables.append(
            table(
                _("Распределение"),
                [
                    text("label", _("Размер пересмотра")),
                    integer("count", _("Наблюдения")),
                    share("share", _("Доля")),
                ],
                c["distribution"],
            )
        )
    section.tables.append(
        table(_("По отчётному году"), [year(), count, median, large], c["by_year"])
    )
    section.tables.append(
        table(
            _("Разделы с наибольшим числом пересмотров"),
            [
                text("name", _("Раздел"), 46),
                count,
                integer("series_count", _("Ряды")),
                median,
                largest,
            ],
            c["sections"],
        )
    )
    section = Section(c["section_name"] or _("Ряды и примеры"))
    doc.sections.append(section)
    name = text("full_title", _("Показатель"), 46)
    if c["series_rows"]:
        section.tables.append(
            table(
                _("Ряды, пересматриваемые чаще всего"),
                [name, count, integer("territory_count", _("Территории")), median, largest],
                c["series_rows"],
            )
        )
    if c["examples"]:
        section.tables.append(
            table(
                _("Примеры крупнейших пересмотров"),
                [
                    integer("n", "№"),
                    name,
                    text("territory_name", _("Территория")),
                    year(),
                    number("first_value", _("Сначала")),
                    number("last_value", _("В итоге")),
                    share("rel_change", _("Изменение")),
                ],
                (dict(r, n=i) for i, r in enumerate(c["examples"], 1)),
            )
        )
        section.tables.append(
            table(
                _("Все версии примеров"),
                [
                    integer("n", "№"),
                    text("publication", _("Издание"), 48),
                    text("edition_label", _("Выпуск"), 18),
                    number("value", _("Значение")),
                ],
                (
                    dict(v, n=i)
                    for i, r in enumerate(c["examples"], 1)
                    for v in revision_trace(r["series_key"], r["territory_code"], r["year"])
                ),
            )
        )
    if c["editions"]:
        doc.sections.append(
            Section(
                _("Издания"),
                tables=[
                    table(
                        _("Активность выпусков"),
                        [
                            text("publication", _("Издание"), 46),
                            text("edition_label", _("Выпуск"), 18),
                            integer("observation_count", _("Наблюдения")),
                            text("first_year", _("Первый год"), 14),
                            text("last_year", _("Последний год"), 14),
                        ],
                        c["editions"],
                    )
                ],
            )
        )


def build_report(c: Context) -> ReportDocument:
    """Передать форматам полный расчёт, даже если на экране раскрыта только его часть."""
    tool = c["tool"]
    doc = ReportDocument(
        str(tool.title),
        subtitle=str(c.get("series_title") or tool.question),
        footer=project_credit(),
    )
    if c.get("year"):
        doc.meta.append((_("Год"), str(c["year"])))
    if c.get("series"):
        doc.meta.extend(
            [
                (_("Показатель"), str(c["series"])),
                (_("Единица измерения"), str(c["series_unit"])),
                (_("Источник данных"), str(c["image_source"])),
            ]
        )
    builders = {
        "inequality": inequality,
        "convergence": convergence,
        "spatial": spatial,
        "index-builder": index_builder,
        "revisions": revisions,
        "correlation": correlation,
    }
    builders[tool.code](doc, c)
    return doc
