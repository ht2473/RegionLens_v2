"""Парные и пространственные связи, исходные и скорректированные уровни значимости."""

from __future__ import annotations

from typing import Any

from django.utils.translation import gettext as _

from apps.exports.reports.base import ReportDocument, Section

from ..core.spatial import LOCAL_PERMUTATIONS, RANDOM_SEED, SIGNIFICANCE_LEVEL
from .common import (
    Context,
    figure,
    inputs,
    integer,
    number,
    region,
    regression,
    table,
    text,
    value,
    year,
)
from .figures import plot, tiles


def _pair(p: Any) -> Context:
    return (
        {
            "pairs": p.pairs,
            "coefficient": p.coefficient,
            "p_value": p.p_value,
            "p_adjusted": p.p_adjusted,
        }
        if p
        else {}
    )


def correlation(doc: ReportDocument, c: Context) -> None:
    method = str(c["methods"][c["method"]])
    doc.meta.append((_("Коэффициент корреляции"), method))
    for axis, col in (("X", c["pair_first"]), ("Y", c["pair_second"])):
        doc.meta.append((axis, f"{col['label']} · {col['year']} · {col['unit']}"))
    doc.summary = str(c["pair_finding"] or "")
    points = c["pair_points"]
    section = Section(
        _("Выбранная пара"), [_("Корреляция сама по себе не доказывает причинную связь.")]
    )
    doc.sections.append(section)
    stats = [
        integer("pairs", _("Пар")),
        number("coefficient", _("Коэффициент")),
        number("p_value", "p", 6),
    ]
    adjusted = number("p_adjusted", _("p с поправкой"), 6)
    note = _(
        "Поправка Бенджамини — Хохберга применяется ко всем парам матрицы. Уровень "
        "значимости — 5 %."
    )
    section.tables.append(
        table(_("Корреляция") + " · " + method, [*stats, adjusted], [c["pair"]], note)
    )
    if points:
        caption = _("Диаграмма рассеяния. Одна точка — один субъект.")
        if c["pair_log"]:
            caption += " " + _("Логарифмическая шкала") + " · " + c["pair_log"].upper()
            section.paragraphs.append(
                _(
                    "На логарифмических осях показаны положительные значения. "
                    "Коэффициент связи рассчитан по всем парам."
                )
            )
        figure(
            section, plot([(r["x"], r["y"]) for r in points], logarithmic=c["pair_log"]), caption
        )
        regression(section, c["pair_fit"])
    if c.get("lag_rows"):
        section.tables.append(
            table(
                _("Сдвиг по времени") + " · Y " + str(c["lag_target_year"]),
                [integer("lag", _("Сдвиг, лет")), year(), *stats],
                (dict(r, **_pair(r["correlation"])) for r in c["lag_rows"]),
                _("Год относится к показателю X."),
            )
        )
    matrix = c["matrix"]
    partial = c["partial"]
    pairs = []
    for i, cells in enumerate(matrix["cells"]):
        for j in range(i):
            pairs.append(
                {
                    "x": c["columns"][j]["title"],
                    "y": c["columns"][i]["title"],
                    **_pair(cells[j]),
                    "partial": partial["rows"][i]["values"][j] if partial else None,
                }
            )
    section = Section(_("Матрица связей"))
    doc.sections.append(section)
    cols = [text("x", "X"), text("y", "Y"), *stats, adjusted]
    if partial:
        cols.append(number("partial", _("Частная")))
        section.paragraphs.append(
            _(
                "Частная корреляция Пирсона рассчитана по полным наблюдениям с "
                "контролем остальных показателей. Число субъектов — %(n)s."
            )
            % {"n": partial["observations"]}
        )
    section.tables.append(table(_("Уникальные пары"), cols, pairs, note))
    doc.sections.append(inputs(c))


def spatial(doc: ReportDocument, c: Context) -> None:
    m = c["global_moran"]
    doc.meta.extend(
        [
            (_("Соседство"), str(c["schemes"][c["scheme"]])),
            (
                _("Множественные сравнения"),
                _("с поправкой") if c["corrected"] else _("без поправки"),
            ),
            (_("Уровень значимости"), value(SIGNIFICANCE_LEVEL, 2)),
            (_("Перестановки для локальных индексов"), str(LOCAL_PERMUTATIONS)),
            (_("Начальное состояние генератора"), str(RANDOM_SEED)),
        ]
    )
    doc.summary = _(
        "Индекс Морана равен %(index)s при p = %(p)s. Значимых локальных индексов — %(n)s."
    ) % {"index": value(m.value), "p": value(m.p_value, 4), "n": c["significant_count"]}
    section = Section(_("Пространственная автокорреляция"))
    doc.sections.append(section)
    section.tables.append(
        table(
            _("Глобальный индекс Морана"),
            [
                integer("observations", _("Субъекты")),
                number("value", "I"),
                number("expected", "E(I)"),
                number("z_score", "z"),
                number("p_value", "p", 5),
                integer("permutations", _("Перестановки")),
            ],
            [m],
        )
    )
    if c["isolated"]:
        section.paragraphs.append(_("Без соседей") + " · " + ", ".join(c["isolated"]))
    if not c["local"]:
        return
    figure(
        section,
        plot([(r.standardized, r.spatial_lag) for r in c["local"]], axes=True),
        _(
            "Диаграмма Морана. По горизонтали — стандартная оценка, по вертикали — "
            "пространственный лаг."
        ),
    )
    section = Section(_("Локальные индексы"))
    doc.sections.append(section)
    if c["tile_grid"]["available"]:
        figure(
            section,
            tiles(c),
            _(
                "Карта локальных пространственных кластеров. Цветом отмечены значимые "
                "результаты, прочерк означает отсутствие оценки."
            ),
        )
    section.tables.append(
        table(
            _("Типы значимого окружения"),
            [
                text("code", _("Код"), 10),
                text("label", _("Окружение")),
                integer("count", _("Субъекты")),
            ],
            c["quadrants"],
        )
    )
    cols = [
        region(),
        number("value", c["series_unit"]),
        integer("neighbours", _("Соседи")),
        number("standardized", "z"),
        number("spatial_lag", _("Лаг")),
        number("local_index", "I"),
        number("p_value", "p", 5),
    ]
    if c["corrected"]:
        cols.append(number("p_adjusted", _("p с поправкой"), 5))
    cols.append(text("result", _("Тип"), 10))
    section.tables.append(
        table(
            _("По субъектам"),
            cols,
            (
                {
                    "name": r.name,
                    "value": r.value,
                    "neighbours": r.neighbours,
                    "standardized": r.standardized,
                    "spatial_lag": r.spatial_lag,
                    "local_index": r.local_index,
                    "p_value": r.p_value,
                    "p_adjusted": r.p_adjusted,
                    "result": r.quadrant if r.is_significant else None,
                }
                for r in c["local"]
            ),
            _("Тип указан только для значимых локальных индексов."),
        )
    )
