"""
Шаг «Что в таблице»: распознавание выбранной таблицы, вопросы и ответы человека в рецепте.

Таблицы — усечённые настоящие файлы ЕБТ и «Регионов России» (``tests/fixtures/userdata``).
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from apps.userdata import jobs, recognize, tables
from apps.userdata.models import Dataset, DatasetVersion, TerritoryLabel

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "userdata"


@pytest.fixture(autouse=True)
def userdata_dir(settings: Any, tmp_path: Path) -> Iterator[Path]:
    settings.USERDATA_DIR = tmp_path / "userdata"
    yield settings.USERDATA_DIR
    shutil.rmtree(settings.USERDATA_DIR, ignore_errors=True)


def _chosen(client: Client, name: str, data: bytes) -> Dataset:
    """Загрузить файл и выбрать его единственную (или лучшую) таблицу."""
    client.post(
        reverse("userdata:upload"), {"action": "upload", "file": SimpleUploadedFile(name, data)}
    )
    dataset = Dataset.objects.latest("created_at")
    version = dataset.current_version
    assert version is not None
    best = next(table for table in version.report["inspection"]["tables"] if table["best"])
    client.post(
        reverse("userdata:file", args=[dataset.public_id]),
        {"action": "choose", "table": best["key"], "encoding": ""},
    )
    return dataset


def _version(dataset: Dataset) -> DatasetVersion:
    return DatasetVersion.objects.get(dataset=dataset)


@pytest.mark.django_db
class TestRecognitionPage:
    """Страница называет форму, роли, периоды и задаёт только нужные вопросы."""

    def test_manual_columns_for_two_regions(self, client: Client) -> None:
        rows = "Регион;2024\nМосква;9\nАмурская область;4"
        dataset = _chosen(client, "субъекты.csv", rows.encode())
        url = reverse("userdata:table", args=[dataset.public_id])
        page = client.get(url)
        assert page.context["result"].form == recognize.UNKNOWN
        assert [column.index for column in page.context["columns"]] == [0, 1]
        assert 'name="role-0"' in page.text and 'name="role-1"' in page.text
        assert "Амурская область" in page.text
        client.post(url, {"action": "next", "role-0": "territory", "role-1": "value"})
        series = client.get(reverse("userdata:series", args=[dataset.public_id]))
        assert series.status_code == 200 and 'class="series-form' in series.text

    def test_long_table(self, client: Client) -> None:
        dataset = _chosen(client, "environment.csv", (FIXTURES / "environment.csv").read_bytes())
        url = reverse("userdata:table", args=[dataset.public_id])
        # Вопросов нет: прочитанное сохраняется само, человек — сразу на проверке.
        first = client.get(url)
        assert first["Location"] == reverse("userdata:series", args=[dataset.public_id])
        assert _version(dataset).recipe["form"] == recognize.LONG
        # Вернувшись поправить разметку, он видит шаг целиком.
        page = client.get(url)
        assert page.status_code == 200
        text = page.text
        assert "Длинная таблица" in text
        assert "85 из 85" in text
        assert "2014–2022" in text
        assert 'name="role-5"' in text
        assert 'value="territory" selected' in text
        assert "Подписи без территории" not in text
        # Сама таблица — первые строки данных под шапкой, роль — над столбцом (в рецепте
        # образца нет — строки берутся из прочитанной таблицы).
        assert "role-table" in text
        assert text.count('<td data-role="territory"') == 8
        assert "Нужно ответить" not in text

    def test_single_table_skips_the_choice(self, client: Client) -> None:
        """
        В файле одна таблица — шаг «Файл» выбирает её сам; вставка — тоже, а к продолжению
        таблицы возвращаются на шаг по ссылке.
        """
        content = (FIXTURES / "environment.csv").read_bytes()
        client.post(
            reverse("userdata:upload"),
            {"action": "upload", "file": SimpleUploadedFile("environment.csv", content)},
        )
        dataset = Dataset.objects.get()
        response = client.get(reverse("userdata:file", args=[dataset.public_id]))
        assert response["Location"] == reverse("userdata:table", args=[dataset.public_id])
        assert _version(dataset).recipe["table"]
        # Таблица выбрана — к шагу можно вернуться.
        assert client.get(reverse("userdata:file", args=[dataset.public_id])).status_code == 200

        first = (FIXTURES / "regions_population_part1.txt").read_text(encoding="utf-8")
        client.post(reverse("userdata:upload"), {"action": "paste", "text": first})
        pasted = Dataset.objects.latest("created_at")
        skipped = client.get(reverse("userdata:file", args=[pasted.public_id]))
        assert skipped["Location"] == reverse("userdata:table", args=[pasted.public_id])
        assert client.get(reverse("userdata:file", args=[pasted.public_id])).status_code == 200

    def test_years_in_columns_with_nested_question(self, client: Client) -> None:
        dataset = _chosen(client, "crime_wide.csv", (FIXTURES / "crime_wide.csv").read_bytes())
        text = client.get(reverse("userdata:table", args=[dataset.public_id])).text
        assert "Годы или периоды — в столбцах" in text
        assert "«Архангельская область» в таблице — вместе с автономным округом" in text
        assert "«Тюменская область» в таблице" in text

    def test_slices_and_totals(self, client: Client) -> None:
        dataset = _chosen(client, "despair.csv", (FIXTURES / "despair.csv").read_bytes())
        text = client.get(reverse("userdata:table", args=[dataset.public_id])).text
        assert "Разрезы" in text
        assert 'name="slice-6" value="Всего" checked' in text
        assert 'name="slice-7" value="T" checked' in text

    def test_pasted_two_parts(self, client: Client) -> None:
        first = (FIXTURES / "regions_population_part1.txt").read_text(encoding="utf-8")
        client.post(reverse("userdata:upload"), {"action": "paste", "text": first})
        dataset = Dataset.objects.get()
        second = (FIXTURES / "regions_population_part2.txt").read_text(encoding="utf-8")
        url = reverse("userdata:file", args=[dataset.public_id])
        client.post(url, {"action": "append", "text": second})
        client.post(url, {"action": "choose", "table": "", "encoding": ""})
        table = reverse("userdata:table", args=[dataset.public_id])
        assert client.get(table).status_code == 302
        text = client.get(table).text
        assert "85 из 85" in text
        assert "2010–2023" in text


@pytest.mark.django_db
class TestAnswers:
    """Ответы человека сохраняются в рецепте и сильнее догадок."""

    def test_nested_answer_and_roles(self, client: Client) -> None:
        dataset = _chosen(client, "crime_wide.csv", (FIXTURES / "crime_wide.csv").read_bytes())
        url = reverse("userdata:table", args=[dataset.public_id])
        response = client.post(
            url,
            {
                "nested-label-1": "Архангельская область",
                "nested-1": "RU-ARK",
                "role-0": "indicator",
            },
        )
        assert response.status_code == 302
        recipe = _version(dataset).recipe
        assert recipe["nested"] == {"Архангельская область": "RU-ARK"}
        assert recipe["roles"]["0"] == "indicator"
        assert recipe["form"] == recognize.WIDE
        assert _version(dataset).state == DatasetVersion.State.DESCRIBED
        text = client.get(url).text
        assert "«Архангельская область» в таблице" not in text
        assert "«Тюменская область» в таблице" in text

    def test_unknown_label_is_chosen_and_remembered(
        self, member_client: Client, member: Any
    ) -> None:
        rows = "Регион;2023\nТатария;1,5\nТверская обл.;2\nМосква;3\nЗагадочный край;4\n"
        dataset = _chosen(member_client, "t.csv", rows.encode("utf-8"))
        url = reverse("userdata:table", args=[dataset.public_id])
        text = member_client.get(url).text
        assert "Подписи без территории: 1" in text
        assert "Загадочный край" in text
        member_client.post(
            url,
            {"label-1": "Загадочный край", "territory-1": "RU-ALT", "remember": "on"},
        )
        assert _version(dataset).recipe["territories"] == {"Загадочный край": "RU-ALT"}
        assert TerritoryLabel.objects.get(owner=member).territory_code == "RU-ALT"
        assert "Подписи без территории" not in member_client.get(url).text

    def test_year_question(self, client: Client) -> None:
        rows = (
            "Регион;Население;ВРП\nМосква;13;25\n"
            "Тверская область;1,2;0,5\nКурская область;1,1;0,6\n"
        )
        dataset = _chosen(client, "показатели.csv", rows.encode("utf-8"))
        url = reverse("userdata:table", args=[dataset.public_id])
        text = client.get(url).text
        assert "Годы в таблице не найдены" in text
        client.post(url, {"year": "2023"})
        assert _version(dataset).recipe["year"] == 2023
        assert "Годы в таблице не найдены" not in client.get(url).text

    def test_year_from_file_name_is_shown_not_asked(self, client: Client) -> None:
        rows = (
            "Регион;Население;ВРП\nМосква;13;25\n"
            "Тверская область;1,2;0,5\nКурская область;1,1;0,6\n"
        )
        dataset = _chosen(client, "показатели_2023.csv", rows.encode("utf-8"))
        url = reverse("userdata:table", args=[dataset.public_id])
        # Спросить не о чем: шаг сам переходит к проверке, год там — с источником.
        response = client.get(url)
        assert response.status_code == 302
        note = "Год 2023 взят из имени файла «показатели_2023»."
        series_page = client.get(reverse("userdata:series", args=[dataset.public_id])).text
        assert note in series_page
        text = client.get(url).text
        assert "Годы в таблице не найдены" not in text
        assert note in text
        # Подставленный год не становится ответом человека; исправленный — становится.
        client.post(url, {"year": "2023", "year-auto": "2023"})
        assert _version(dataset).recipe["year"] is None
        client.post(url, {"year": "2022", "year-auto": "2023"})
        assert _version(dataset).recipe["year"] == 2022

    def test_foreign_labels_and_choices_are_ignored(self, client: Client) -> None:
        dataset = _chosen(client, "environment.csv", (FIXTURES / "environment.csv").read_bytes())
        url = reverse("userdata:table", args=[dataset.public_id])
        client.post(
            url, {"label-1": "Чужая подпись", "territory-1": "RU-ALT", "role-1": "drop table"}
        )
        recipe = _version(dataset).recipe
        assert recipe["territories"] == {}
        assert recipe["roles"]["1"] == recognize.INDICATOR

    def test_other_session_gets_404(self, client: Client) -> None:
        dataset = _chosen(client, "environment.csv", (FIXTURES / "environment.csv").read_bytes())
        stranger = Client()
        url = reverse("userdata:table", args=[dataset.public_id])
        assert stranger.get(url).status_code == 404
        assert stranger.post(url, {"year": "2020"}).status_code == 404
        status = reverse("userdata:table-status", args=[dataset.public_id])
        assert stranger.get(status).status_code == 404


@pytest.mark.django_db
class TestLargeTables:
    """Большая таблица разбирается сводкой DuckDB; очень большая — отдельным процессом."""

    def test_summary_inline(self, client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(tables, "SMALL_TABLE_BYTES", 1000)
        dataset = _chosen(client, "despair.csv", (FIXTURES / "despair.csv").read_bytes())
        text = client.get(reverse("userdata:table", args=[dataset.public_id])).text
        assert "Длинная таблица" in text
        version = _version(dataset)
        assert version.report["profile_state"] == jobs.READY
        assert version.report["profile"]["rows"] == 2257

    def test_summary_in_background(self, client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(tables, "SMALL_TABLE_BYTES", 1000)
        monkeypatch.setattr(jobs, "INLINE_BYTES", 1000)
        launched: list[int] = []
        monkeypatch.setattr(jobs, "launch", lambda version: launched.append(version.pk))
        dataset = _chosen(client, "despair.csv", (FIXTURES / "despair.csv").read_bytes())
        url = reverse("userdata:table", args=[dataset.public_id])
        page = client.get(url)
        assert "Разбираем таблицу…" in page.text
        assert 'role="status"' in page.text
        status = reverse("userdata:table-status", args=[dataset.public_id])
        assert "Разбираем таблицу…" in client.get(status).text
        version = _version(dataset)
        assert launched == [version.pk]
        jobs.summarize(version)
        done = client.get(status)
        assert done.status_code == 204
        assert done["HX-Refresh"] == "true"
        assert "Длинная таблица" in client.get(url).text

    def test_failed_background_profile_offers_recovery(
        self, client: Client, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(tables, "SMALL_TABLE_BYTES", 1000)
        ds = _chosen(client, "despair.csv", (FIXTURES / "despair.csv").read_bytes())
        jobs.mark(_version(ds), profile_state=jobs.FAILED)
        status = client.get(reverse("userdata:table-status", args=[ds.public_id]))
        assert status.status_code == 204
        assert status["HX-Refresh"] == "true"
        page = client.get(reverse("userdata:table", args=[ds.public_id]))
        assert reverse("userdata:upload") in page.text
        assert "Загрузить другой файл" in page.text


@pytest.mark.django_db
def test_nested_choice_is_bound_to_the_region(client: Client) -> None:
    ds = _chosen(client, "crime_wide.csv", (FIXTURES / "crime_wide.csv").read_bytes())
    url = reverse("userdata:table", args=[ds.public_id])
    page = client.get(url)
    assert len(page.context["nested"]) == 2
    response = client.post(
        url,
        {
            "action": "next",
            "nested-label-1": "Архангельская область",
            "nested-1": "RU-TYU",
            "nested-label-2": "Тюменская область",
            "nested-2": "none",
        },
    )
    assert response.url == url
    assert _version(ds).recipe["nested"] == {"Тюменская область": "none"}
    series = reverse("userdata:series", args=[ds.public_id])
    client.get(series)
    assert not _version(ds).report.get("extract", {}).get("series")
    response = client.post(
        url,
        {
            "action": "next",
            "nested-label-1": "Архангельская область",
            "nested-1": "RU-ARK",
        },
    )
    assert response.url == series
    page = client.get(url, {"edit_nested": "1"})
    assert {q.label: q.choice for q in page.context["nested"]} == _version(ds).recipe["nested"]
    client.post(
        url, {"action": "omit-nested", "nested-label-2": "Тюменская область", "nested-2": "RU-TYU"}
    )
    assert _version(ds).recipe["nested"] == {
        "Архангельская область": "RU-ARK",
        "Тюменская область": "RU-TYU",
    }
