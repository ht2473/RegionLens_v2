"""Промежуточное представление отчёта, общее для всех форматов вывода."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from django.conf import settings
from django.utils.translation import get_language, gettext

# Виды столбцов: от них зависят выравнивание, формат числа и ширина.
COLUMN_TEXT = "text"
COLUMN_NUMBER = "number"
COLUMN_INTEGER = "integer"
COLUMN_PERCENT = "percent"


@dataclass(frozen=True, slots=True)
class Column:
    """Столбец таблицы отчёта."""

    key: str
    title: str
    kind: str = COLUMN_TEXT
    width: int = 16
    # Знаков после запятой в текстовых форматах; выгрузки таблиц хранят значение целиком.
    decimals: int = 2

    @property
    def is_numeric(self) -> bool:
        """Признак числового столбца."""
        return self.kind in {COLUMN_NUMBER, COLUMN_INTEGER, COLUMN_PERCENT}


@dataclass(slots=True)
class Table:
    """Таблица отчёта."""

    columns: list[Column]
    rows: list[dict[str, Any]]
    title: str = ""
    note: str = ""
    initial_period: str = ""
    breaks: list[int] = field(default_factory=list)
    row_breaks: list[list[int]] = field(default_factory=list)

    def breaks_for(self, index: int) -> list[int]:
        """Границы сопоставимости этого ряда или общие для всего набора."""
        return self.row_breaks[index] if index < len(self.row_breaks) else self.breaks

    @property
    def row_count(self) -> int:
        """Число строк таблицы."""
        return len(self.rows)


@dataclass(slots=True)
class Section:
    """Раздел отчёта: заголовок, пояснения и таблицы."""

    heading: str = ""
    paragraphs: list[str] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)
    images: list[bytes] = field(default_factory=list)
    captions: list[str] = field(default_factory=list)

    def figures(self) -> list[tuple[bytes, str]]:
        """Рисунки с подписями в порядке их следования на странице."""
        return [
            (image, self.captions[i] if i < len(self.captions) else self.heading)
            for i, image in enumerate(self.images)
        ]


@dataclass(slots=True)
class ReportDocument:
    """Готовый к выводу отчёт; реквизиты ``meta`` — в начале документа."""

    title: str
    subtitle: str = ""
    meta: list[tuple[str, str]] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    footer: str = ""
    calculation: dict[str, Any] = field(default_factory=dict)
    summary: str = ""
    brief: bool = False

    @property
    def row_count(self) -> int:
        """Общее число строк во всех таблицах отчёта."""
        return sum(table.row_count for section in self.sections for table in section.tables)

    @property
    def tables(self) -> list[Table]:
        """Все таблицы отчёта по порядку."""
        return [table for section in self.sections for table in section.tables]


def profile_name(user: Any) -> str:
    """Для отчёта берём ту же подпись, что в меню профиля."""
    if not getattr(user, "is_authenticated", False):
        return ""
    name = " ".join(user.get_short_name().split())
    return name if "@" not in name else ""


def project_credit(profile: str = "") -> str:
    """Указан профиль выгрузки, а не владелец таблицы или автор методики."""
    product = f"{settings.PROJECT_NAME} {settings.PROJECT_VERSION}"
    if profile:
        return product + " · " + gettext("Профиль — %(name)s") % {"name": profile}
    return product


def format_value(value: Any, column: Column) -> str:
    """Привести значение к строке для текстовых форматов; пропуск — тире."""
    if value is None or value == "":
        return "—"
    if column.key == "year":
        return str(value)
    english = (get_language() or "ru").startswith("en")
    if column.kind == COLUMN_INTEGER:
        text = f"{int(value):,}"
        return text if english else text.replace(",", " ")
    if column.kind == COLUMN_PERCENT:
        return f"{float(value) * 100:.1f} %"
    if column.kind == COLUMN_NUMBER:
        text = f"{float(value):,.{column.decimals}f}"
        return text if english else text.replace(",", " ").replace(".", ",")
    return str(value)
