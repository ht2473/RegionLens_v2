"""Выгрузки инструментов используют те же ряды, годы и выборки, что и страница."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from django.test import Client
from django.urls import reverse

from apps.catalog.models import Series
from tests.support import synthetic

pytestmark = [pytest.mark.integration, pytest.mark.django_db]


@pytest.fixture
def keys(warehouse: Any) -> list[str]:
    return [
        Series.objects.get(indicator__code=code).key
        for code in (synthetic.POPULATION_CODE, synthetic.WAGE_CODE, synthetic.UNEMPLOYMENT_CODE)
    ]


@pytest.mark.parametrize(
    "tool", ["inequality", "convergence", "correlation", "spatial", "index-builder", "revisions"]
)
def test_report_repeats_screen(client: Client, keys: list[str], tool: str) -> None:
    """Результат строится и без клиентского снимка. Диаграмма дополняет таблицы."""
    params: dict[str, Any] = {"series": keys[0]}
    if tool in {"index-builder", "correlation"}:
        params = {"series": keys, "year": 2018}
    if tool == "revisions":
        params = {}
    screen = client.get(reverse(f"analytics:{tool}"), params)
    path = screen.context["analysis_export_url"]
    assert path.startswith(reverse("analytics:report", args=[tool]))
    assert "data-report-open" in screen.content.decode()
    query = parse_qs(urlsplit(path).query)
    if tool in {"index-builder", "correlation"}:
        assert query["series"] == keys
    separator = "&" if query else "?"
    response = client.get(f"{path}{separator}format=html")
    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    assert b"data:image/png;base64," in response.content
    assert b"<table" in response.content
    preview = client.get(f"{path}{separator}outline=1&format=xlsx").json()
    assert preview["title"] == str(screen.context["tool"].title)
    assert all(t["count"] > 0 for t in preview["tables"])
    if tool == "inequality":
        assert str(screen.context["snapshot"]["count"]) in preview["summary"]
    if tool == "index-builder":
        assert preview["tables"][0]["count"] == len(screen.context["ranking"])


def test_refreshed_parameters(client: Client, keys: list[str]) -> None:
    """В заголовок попадает адрес нового расчёта без посторонних параметров."""
    params: dict[str, Any] = {
        "series": keys[1:],
        "year": 2018,
        "weighting": "expert",
        f"weight:{keys[2]}": "3",
        "direction": f"{keys[2]}:positive",
        "token": "ignored",
    }
    screen = client.get(
        reverse("analytics:index-builder"),
        params,
        HTTP_HX_REQUEST="true",
        HTTP_HX_TARGET="analytics-results",
    )
    assert 'id="analysis-report"' in screen.content.decode()
    assert 'hx-swap-oob="true"' in screen.content.decode()
    path = screen.context["analysis_export_url"]
    query = parse_qs(urlsplit(path).query)
    assert "token" not in query
    assert query["year"] == ["2018"]
    assert query[f"weight:{keys[2]}"] == ["3.0"]
    assert f"{keys[2]}:positive" in query["direction"]
    response = client.get(path + "&format=pdf")
    assert response.content.startswith(b"%PDF")


def test_report_blocks_disallowed_series(client: Client, keys: list[str]) -> None:
    """Даже один закрытый ряд запрещает выгрузку всей смешанной матрицы."""
    path = reverse("analytics:report", args=["correlation"])
    with patch(
        "apps.analytics.reports.endpoint.exportable", side_effect=lambda key: key != keys[1]
    ):
        screen = client.get(reverse("analytics:correlation"), {"series": keys})
        assert screen.context["analysis_export_url"] == ""
        assert client.get(path, {"series": keys}).status_code == 404


def test_stale_year_is_not_replaced_in_report(client: Client, keys: list[str]) -> None:
    path = reverse("analytics:report", args=["inequality"])
    assert client.get(path, {"series": keys[0], "year": "1750"}).status_code == 400


def test_report_budget_precedes_calculation(client: Client) -> None:
    path = reverse("analytics:report", args=["spatial"])
    with (
        patch("apps.analytics.reports.endpoint.allow", return_value=False),
        patch("apps.analytics.views.SpatialView.build_context") as compute,
    ):
        assert client.get(path).status_code == 429
        compute.assert_not_called()
