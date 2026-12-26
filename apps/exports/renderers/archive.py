"""Все таблицы в машинном формате с паспортом набора и описанием для чтения."""

from __future__ import annotations

import io
import json
from dataclasses import replace
from zipfile import ZIP_DEFLATED, ZipFile

from django.core.serializers.json import DjangoJSONEncoder
from django.utils.translation import gettext

from ..reports.base import ReportDocument, Section
from . import table_csv
from .overview import summary


def render(document: ReportDocument) -> bytes:
    """Сохранить порядок разделов, реквизиты, единицы и ограничения сопоставимости."""
    lead = summary(document)
    description = [
        document.title,
        document.subtitle,
        lead,
        gettext(
            "CSV в кодировке UTF-8. Разделитель — запятая, десятичный знак — точка. "
            "Пустое поле означает пропуск."
        ),
        *[f"{name} — {value}" for name, value in document.meta],
    ]
    tables: list[dict[str, object]] = []
    sections = []
    buffer = io.BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for index, section in enumerate(document.sections, start=1):
            description.extend([section.heading, *section.paragraphs])
            sections.append(
                {"number": index, "heading": section.heading, "paragraphs": section.paragraphs}
            )
            for table in section.tables:
                filename = f"table-{len(tables) + 1:02}.csv"
                description.extend([f"{filename} · {table.title or section.heading}", table.note])
                archive.writestr(
                    filename,
                    table_csv.render(replace(document, sections=[Section(tables=[table])])),
                )
                tables.append(
                    {
                        "file": filename,
                        "section": index,
                        "title": table.title,
                        "note": table.note,
                        "rows": table.row_count,
                        "columns": [
                            {"key": c.key, "title": c.title, "kind": c.kind, "decimals": c.decimals}
                            for c in table.columns
                        ],
                        "breaks": table.breaks,
                        "row_breaks": table.row_breaks,
                    }
                )
        metadata = {
            "title": document.title,
            "subtitle": document.subtitle,
            "summary": lead,
            "meta": document.meta,
            "calculation": document.calculation,
            "credit": document.footer,
            "sections": sections,
            "tables": tables,
        }
        description.append(document.footer)
        archive.writestr("README.txt", "\n\n".join(filter(None, description)) + "\n")
        archive.writestr(
            "metadata.json",
            json.dumps(
                metadata, ensure_ascii=False, indent=2, cls=DjangoJSONEncoder, allow_nan=False
            ),
        )
    return buffer.getvalue()
