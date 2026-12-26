"""Перечень аналитических инструментов с вопросом, на который отвечает каждый."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.urls import reverse
from django.utils.translation import gettext_lazy as _


@dataclass(frozen=True, slots=True)
class Tool:
    """Описание одного аналитического инструмента."""

    code: str
    url_name: str
    title: Any
    question: Any
    summary: Any
    methods: Any
    icon: str = "activity"
    # Код инструмента, разбор которого этот продолжает.
    parent: str = ""

    @property
    def url(self) -> str:
        """Адрес страницы инструмента."""
        return reverse(f"analytics:{self.url_name}")


TOOLS: tuple[Tool, ...] = (
    Tool(
        code="inequality",
        url_name="inequality",
        title=_("Неравенство"),
        question=_("Насколько различаются регионы?"),
        summary=_("Сравните разброс значений за год и проследите, как менялся разрыв."),
        methods=_("Джини · Тейл · Аткинсон · коэффициент вариации · децильный коэффициент"),
        icon="inequality",
    ),
    Tool(
        code="convergence",
        url_name="convergence",
        title=_("Конвергенция"),
        question=_("Сокращается ли разрыв со временем?"),
        summary=_("Проверьте, быстрее ли растут регионы с низким начальным значением."),
        methods=_("сигма-конвергенция · абсолютная и условная бета-конвергенция"),
        icon="convergence",
        parent="inequality",
    ),
    Tool(
        code="correlation",
        url_name="correlation",
        title=_("Корреляции"),
        question=_("Какие показатели связаны?"),
        summary=_("Выберите пару показателей и оцените силу и надёжность связи."),
        methods=_("Пирсон · Спирмен · Кендалл · частная корреляция · регрессия"),
        icon="correlation",
    ),
    Tool(
        code="spatial",
        url_name="spatial",
        title=_("Пространственный анализ"),
        question=_("Похожи ли соседние регионы?"),
        summary=_("Найдите на карте группы соседей с высокими или низкими значениями."),
        methods=_("индекс Морана · LISA · матрица соседства · перестановочные оценки"),
        icon="spatial",
    ),
    Tool(
        code="index-builder",
        url_name="index-builder",
        title=_("Интегральные индексы"),
        question=_("Как составить свой рейтинг?"),
        summary=_("Выберите показатели и их веса. Проверьте, как метод расчёта влияет на места."),
        methods=_("5 способов нормализации · 5 способов весов · 4 схемы свёртки"),
        icon="index",
    ),
    Tool(
        code="revisions",
        url_name="revisions",
        title=_("Пересмотры статистики"),
        question=_("Какие данные уточняли чаще?"),
        summary=_("Сопоставьте значения за один год в разных выпусках статистики."),
        methods=_("сопоставление версий наблюдений по выпускам изданий"),
        icon="revisions",
    ),
)


TOOLS_BY_CODE: dict[str, Tool] = {tool.code: tool for tool in TOOLS}
