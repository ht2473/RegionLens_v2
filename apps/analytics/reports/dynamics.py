"""Срез и динамика неравенства, сигма- и бета-конвергенция."""

from __future__ import annotations

from django.utils.translation import gettext as _

from apps.exports.reports.base import ReportDocument, Section

from .common import (
    Context,
    figure,
    integer,
    number,
    region,
    regression,
    share,
    table,
    text,
    value,
    year,
)
from .figures import plot


def _period(doc: ReportDocument, c: Context) -> Section:
    """Реальный состав может отличаться от запрошенного при недостатке наблюдений."""
    span = f"{c['first_year']}–{c['last_year']}"
    membership = (
        _("Постоянный состав") if c["constant_used"] else _("Доступный состав каждого года")
    )
    if c["constant_used"]:
        membership += " · " + str(c["composition"]["constant"])
    doc.meta.extend([(_("Период"), span), (_("Состав динамики"), membership)])
    result = Section(_("Динамика") + " · " + span, [membership])
    if not c["constant_used"] and c["composition_mode"] == "constant":
        result.paragraphs.append(_("Для постоянного состава недостаточно наблюдений."))
    if c["breaks"]:
        if c["methodological_breaks"]:
            result.paragraphs.append(str(c["breaks_consequence"]))
            doc.summary += " " + str(c["breaks_consequence"])
        result.tables.append(
            table(
                _("Разрывы сопоставимости"),
                [year(), text("label", _("Тип")), text("description", _("Пояснение"), 66)],
                c["breaks"],
            )
        )
    comp = c["composition"]
    if comp["sparse"]:
        result.paragraphs.append(
            _("Недостаточное покрытие") + " · " + ", ".join(map(str, comp["sparse"]))
        )
    if comp["outsiders"]:
        result.tables.append(
            table(
                _("Вне постоянного состава"),
                [
                    region(),
                    text("first_year", _("Первый год"), 16),
                    text("last_year", _("Последний год"), 16),
                    integer("gaps", _("Пропуски")),
                ],
                (row for key in ("entered", "left", "gapped") for row in comp[key]),
            )
        )
    return result


def inequality(doc: ReportDocument, c: Context) -> None:
    snap = c["snapshot"]
    doc.meta.extend(
        [
            (_("Единица наблюдения"), str(c["weighting_options"][c["weighting"]])),
            (_("Индекс Аткинсона") + " · ε", value(c["epsilon"], 2)),
        ]
    )
    if snap["available"]:
        _snapshot(doc, c)
    _timeline(doc, c)


def _snapshot(doc: ReportDocument, c: Context) -> None:
    snap = c["snapshot"]
    labels = c["measure_labels"]
    if snap["by_code"]["gini"].is_available:
        doc.summary = _(
            "Коэффициент Джини за %(year)s год равен %(gini)s. В срез вошло субъектов — %(n)s."
        ) % {"year": c["year"], "gini": value(snap["by_code"]["gini"].value), "n": snap["count"]}
    else:
        doc.summary = _("Коэффициент Джини не рассчитан.") + " " + str(snap["by_code"]["gini"].note)
    if c["per_capita"]:
        doc.summary += " " + _("Сравнение сумм зависит от размера регионов.")
    section = Section(_("Срез за год") + " · " + str(c["year"]))
    doc.sections.append(section)
    section.tables.append(
        table(
            _("Меры неравенства"),
            [
                text("name", _("Мера")),
                number("value", _("Значение")),
                text("note", _("Пояснение"), 54),
            ],
            (
                {
                    "name": labels[m.code]["title"],
                    "value": m.value,
                    "note": m.note or labels[m.code]["hint"],
                }
                for m in snap["measures"]
            ),
        )
    )
    section.tables.append(
        table(
            _("Распределение"),
            [
                integer("count", _("Субъекты")),
                number("mean", _("Среднее")),
                number("median", _("Медиана")),
                number("min", _("Минимум")),
                number("max", _("Максимум")),
            ],
            [snap],
        )
    )
    if c["hidden_year"]:
        section.paragraphs.append(_("Скрыто источником") + " · " + str(c["hidden_year"]))
    if c["bounds"]:
        section.tables.append(
            table(
                _("Границы оценок"),
                [
                    text("label", _("Мера")),
                    number("low", _("Минимум")),
                    number("high", _("Максимум")),
                ],
                (
                    {"label": b["title"], "low": b["bounds"].low, "high": b["bounds"].high}
                    for b in c["bounds"].values()
                ),
            )
        )
    if snap["lorenz"]:
        figure(
            section,
            plot([(r["population"], r["value"]) for r in snap["lorenz"]], diagonal=True),
            _(
                "Кривая Лоренца. По горизонтали — накопленная доля веса, по вертикали "
                "— доля значения. Диагональ показывает равенство."
            ),
        )
    for key, title in (("top", _("Наибольшие значения")), ("bottom", _("Наименьшие значения"))):
        if c["extremes"].get(key):
            section.tables.append(
                table(title, [region(), number("value", c["series_unit"])], c["extremes"][key])
            )


def _timeline(doc: ReportDocument, c: Context) -> None:
    snap = c["snapshot"]
    labels = c["measure_labels"]
    if c["timeline"]:
        section = _period(doc, c)
        doc.sections.append(section)
        change = c["period_change"]
        if change:
            section.tables.insert(
                0,
                table(
                    _("Изменение за период"),
                    [
                        text("title", _("Мера")),
                        number("start", str(change["first_year"])),
                        number("end", str(change["last_year"])),
                        share("change", _("Изменение")),
                    ],
                    change["measures"],
                ),
            )
        for codes in (("gini", "theil", "cv"), ("atkinson", "decile", "range")):
            section.tables.append(
                table(
                    _("Динамика мер"),
                    [
                        year(),
                        integer("count", _("Субъекты")),
                        integer("hidden", _("Скрыто")),
                        *[number(k, str(labels[k]["title"])) for k in codes],
                    ],
                    (
                        dict(r, **r["measures"], hidden=c["hidden"].get(r["year"], 0))
                        for r in c["timeline"]
                    ),
                )
            )
        points = [
            (r["year"], r["measures"]["gini"])
            for r in c["timeline"]
            if r["measures"].get("gini") is not None
        ]
        if len(points) > 1:
            figure(
                section,
                plot(points, annual=True, breaks=[b["year"] for b in c["breaks"]]),
                _("Коэффициент Джини по годам") + " · " + doc.meta[-1][1],
            )
    d = c["decomposition"]
    if d:
        doc.sections.append(
            Section(
                _("Разложение индекса Тейла"),
                tables=[
                    table(
                        _("Составляющие"),
                        [
                            number("total", _("Всего")),
                            number("between", _("Между округами")),
                            number("within", _("Внутри округов")),
                            share("between_share", _("Доля между округами")),
                            share("within_share", _("Доля внутри округов")),
                        ],
                        [d],
                    ),
                    table(
                        _("Федеральные округа"),
                        [
                            text("name", _("Округ")),
                            integer("size", _("Субъекты")),
                            number("mean", _("Среднее")),
                            share("share", _("Доля")),
                            number("theil", _("Индекс Тейла")),
                            number("contribution", _("Вклад")),
                        ],
                        d.groups,
                    ),
                ],
            )
        )
    if c.get("robustness"):
        doc.sections.append(
            Section(
                _("Проверка устойчивости"),
                tables=[
                    table(
                        _("Варианты состава"),
                        [
                            text("label", _("Состав")),
                            integer("count", _("Субъекты")),
                            number("gini", _("Джини")),
                            number("theil", _("Тейл")),
                            share("between", _("Между округами")),
                            share("gini_change", _("Изменение Джини")),
                        ],
                        (
                            dict(r, label=c["robustness_variants"][r["variant"]])
                            for r in c["robustness"]["rows"]
                        ),
                    )
                ],
            )
        )
    if snap.get("lorenz"):
        doc.sections.append(
            Section(
                _("Кривая Лоренца"),
                tables=[
                    table(
                        _("Накопленные доли"),
                        [share("population", _("Доля веса")), share("value", _("Доля значения"))],
                        snap["lorenz"],
                    )
                ],
            )
        )


def convergence(doc: ReportDocument, c: Context) -> None:
    trend = c["sigma_trend"]
    doc.meta.append((_("Модель"), str(c["modes"][c["mode"]])))
    if trend["available"]:
        doc.summary = _("Разброс логарифмов изменился с %(first)s до %(last)s.") % {
            "first": value(trend["first"].std_log),
            "last": value(trend["last"].std_log),
        }
    section = _period(doc, c)
    doc.sections.append(section)
    if c["sigma"]:
        section.tables.insert(
            0,
            table(
                _("Сигма-конвергенция"),
                [
                    year(),
                    integer("count", _("Субъекты")),
                    number("mean", _("Среднее")),
                    number("std_log", _("Разброс логарифмов")),
                    number("coef_variation", _("Коэффициент вариации")),
                ],
                c["sigma"],
            ),
        )
        figure(
            section,
            plot(
                [(r.year, r.std_log) for r in c["sigma"]],
                annual=True,
                breaks=[b["year"] for b in c["breaks"]],
            ),
            _("Разброс логарифмов по годам"),
        )
        regression(section, trend.get("fit"))
    beta = c["beta"]
    if beta:
        section = Section(_("Бета-конвергенция"))
        doc.sections.append(section)
        section.tables.append(
            table(
                _("Оценка сближения"),
                [
                    number("beta", "β", 6),
                    share("speed", _("Скорость за год")),
                    number("half_life", _("Полупериод, лет"), 2),
                ],
                [beta],
            )
        )
        regression(section, beta.fit)
        figure(
            section,
            plot([(p["x"], p["y"]) for p in beta.points]),
            _(
                "По горизонтали — логарифм начального уровня, по вертикали — "
                "среднегодовой логарифмический рост в долях."
            ),
        )
        section.tables.append(
            table(
                _("Рост по регионам"),
                [
                    region(),
                    text("group", _("Округ")),
                    number("start", str(beta.first_year)),
                    number("end", str(beta.last_year)),
                    number("x", _("Логарифм уровня")),
                    share("y", _("Рост за год")),
                ],
                (
                    dict(p, group=c["districts"].get(p["district"], p["district"]))
                    for p in beta.points
                ),
            )
        )
    if c.get("robustness"):
        verdict = {
            "converging": _("сближение"),
            "diverging": _("расхождение"),
            "none": _("без устойчивого изменения"),
        }
        doc.sections.append(
            Section(
                _("Проверка устойчивости"),
                tables=[
                    table(
                        _("Варианты состава"),
                        [
                            text("label", _("Состав")),
                            integer("count", _("Субъекты")),
                            text("sigma", "σ"),
                            text("beta", "β"),
                            number("beta_value", _("Оценка β"), 6),
                            number("beta_p", "p", 6),
                            number("half_life", _("Полупериод, лет")),
                        ],
                        (
                            dict(
                                r,
                                label=c["robustness_variants"][r["variant"]],
                                sigma=verdict.get(r["sigma"]),
                                beta=verdict.get(r["beta"]),
                            )
                            for r in c["robustness"]["rows"]
                        ),
                    )
                ],
            )
        )
