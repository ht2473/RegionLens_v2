"""Выгрузка рассчитанного варианта инструмента с теми же правами, что у исходных рядов."""

from __future__ import annotations

from typing import Any

from django.http import Http404, HttpRequest, HttpResponse, QueryDict
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET

from apps.core.throttle import allow
from apps.exports.views import DOCUMENT_LIMIT, DOCUMENT_WINDOW
from apps.warehouse.routing import exportable, is_user_key

from .. import views

TOOLS = {
    cls.tool_code: cls
    for cls in (
        views.InequalityView,
        views.ConvergenceView,
        views.CorrelationView,
        views.SpatialView,
        views.IndexBuilderView,
        views.RevisionsView,
    )
}


def _keys(ctx: dict[str, Any]) -> list[str]:
    if ctx.get("series"):
        return [ctx["series"].key]
    return list(ctx.get("selected_keys", []))


def _ready(ctx: dict[str, Any]) -> bool:
    return bool(
        (ctx.get("snapshot") or {}).get("available")
        or ctx.get("sigma")
        or ctx.get("pair")
        or ctx.get("global_moran")
        or ctx.get("scores")
        or (ctx.get("summary") or {}).get("observations")
    )


def parameters(ctx: dict[str, Any]) -> QueryDict:
    """Зафиксировать и значения по умолчанию, включая реальные годы после смены ряда."""
    query = QueryDict(mutable=True)
    keys = _keys(ctx)
    if keys:
        query.setlist("series", keys)
    for field in ctx["date_fields"]:
        if field["value"] is not None:
            query[field["name"]] = str(field["value"])
    for key in (
        "method",
        "mode",
        "epsilon",
        "weighting",
        "scheme",
        "normalization",
        "aggregation",
        "compare",
        "section",
    ):
        if key in ctx and ctx[key] != "":
            query[key] = str(ctx[key])
    if ctx.get("composition_mode"):
        query["composition"] = ctx["composition_mode"]
    if ctx.get("corrected") is False:
        query["correction"] = ctx["no_correction"]
    if ctx.get("pair"):
        query["x"] = ctx["pair_first"]["key"]
        query["y"] = ctx["pair_second"]["key"]
        if ctx.get("pair_log"):
            query["log"] = ctx["pair_log"]
    if ctx.get("weight_rows"):
        query.setlist("direction", [f"{c['key']}:{c['polarity']}" for c in ctx["columns"]])
        if ctx["weighting"] == "expert":
            for col, weight in zip(ctx["columns"], ctx["expert_weights"], strict=True):
                query["weight:" + col["key"]] = str(weight)
    return query


def menu_url(ctx: dict[str, Any]) -> str:
    """Не предлагать выгрузку при пустом расчёте или доступе только для просмотра."""
    if not _ready(ctx) or not all(exportable(key) for key in _keys(ctx)):
        return ""
    return reverse("analytics:report", args=[ctx["tool"].code], query=parameters(ctx))


@require_GET
def report_view(request: HttpRequest, tool: str) -> HttpResponse:
    """Повторить расчёт страницы с ограничением и свежих расчётов, и документов."""
    from apps.exports.delivery import deliver_report

    from .results import build_report

    if tool not in TOOLS:
        raise Http404
    if not allow(request, "documents", limit=DOCUMENT_LIMIT, window=DOCUMENT_WINDOW):
        return HttpResponse(
            _("Слишком много выгрузок подряд. Повторите через несколько минут."), status=429
        )
    requested = request.GET.getlist("series")
    if not all(exportable(key) for key in requested):
        raise Http404

    view = TOOLS[tool]()
    view.setup(request)
    response = view.get(request)
    if view.busy:
        return HttpResponse(
            _("Слишком много расчётов подряд. Повторите через несколько минут."), status=429
        )
    if not isinstance(response, TemplateResponse) or not response.context_data:
        raise Http404
    ctx = response.context_data
    if not ctx["warehouse_ready"]:
        return HttpResponse(_("Данные ещё не загружены"), status=503)
    keys = _keys(ctx)
    if (requested and requested != keys) or not all(exportable(key) for key in keys):
        raise Http404
    query = parameters(ctx)
    if not _ready(ctx) or any(
        name in request.GET and request.GET[name] != query.get(name)
        for name in (
            "year",
            "first",
            "last",
            "section",
            "x",
            "y",
            "scheme",
            "method",
            "mode",
            "weighting",
            "normalization",
            "aggregation",
            "composition",
            "compare",
            "log",
            "correction",
        )
    ):
        return HttpResponse(_("Проверьте параметры расчёта и повторите выгрузку."), status=400)
    report = build_report(ctx)
    if not any(map(is_user_key, keys)):
        report.calculation = {"tool": tool, "parameters": dict(query.lists())}
    return deliver_report(request, report, slug="analytics-" + tool)
