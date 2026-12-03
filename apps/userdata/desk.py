"""Рабочий стол раздела «Свои данные»: недавние исследования и таблицы карточками."""

from __future__ import annotations

from dataclasses import dataclass, field

from apps.workspace.thumbs import Thumb, study_thumb

from . import studies
from .models import Dataset, DatasetVersion, Study

# Названий таблиц под карточкой исследования.
SOURCES_SHOWN = 2


@dataclass(slots=True)
class StudyCard:
    """Исследование на столе: число карточек, свои таблицы в нём и миниатюра."""

    study: Study
    cards: int
    thumbnail: Thumb
    sources: list[str] = field(default_factory=list)


@dataclass(slots=True)
class TableRow:
    """Таблица на столе: собрана или черновик, в скольких исследованиях, куда продолжить."""

    dataset: Dataset
    version: DatasetVersion | None
    built: bool
    studies: int = 0
    continue_url: str = ""


def study_cards(items: list[Study], titles: dict[str, str]) -> list[StudyCard]:
    """Карточки исследований с миниатюрами и названиями своих таблиц."""
    found = []
    for study in items:
        blocks = studies.blocks_of(study)
        codes = studies.dataset_codes(study)
        found.append(
            StudyCard(
                study=study,
                cards=sum(1 for block in blocks if block["kind"] != studies.TEXT),
                sources=[
                    titles[code]
                    for code in sorted(codes)
                    if code in titles and titles[code].casefold() != study.title.casefold()
                ][:SOURCES_SHOWN],
                thumbnail=study_thumb(study, blocks),
            )
        )
    return found


def table_rows(datasets: list[Dataset], items: list[Study]) -> list[TableRow]:
    """Таблицы: собранные — с числом исследований, где они есть; черновики — с шагом мастера."""
    from .pages import continue_url

    used: dict[str, int] = {}
    for study in items:
        for code in studies.dataset_codes(study):
            used[code] = used.get(code, 0) + 1
    rows = []
    for dataset in datasets:
        version = dataset.current_version
        built = version is not None and version.state == DatasetVersion.State.BUILT
        rows.append(
            TableRow(
                dataset=dataset,
                version=version,
                built=built,
                studies=used.get(dataset.code, 0),
                continue_url="" if built else continue_url(dataset, version),
            )
        )
    return rows
