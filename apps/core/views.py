"""Витрина, страницы «О проекте» и «Условия использования», служебные проверки состояния."""

from __future__ import annotations

import logging
from datetime import date, timedelta
from itertools import pairwise
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.db import DatabaseError, connection
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.template.response import TemplateResponse
from django.utils import timezone
from django.utils.cache import patch_cache_control
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from django.views.generic import TemplateView

from apps.catalog.indicator import series_descriptor
from apps.catalog.models import SeriesBreak, Territory
from apps.core import atlas, documents, showcase, showcase_pair, structured_data
from apps.core.navigation import SITE_SECTIONS, Crumb, build_breadcrumbs
from apps.core.templatetags.sights import panoramas
from apps.search.constants import EXAMPLES as SEARCH_EXAMPLES
from apps.warehouse.duckdb_client import WarehouseNotBuiltError
from apps.warehouse.queries import warehouse_summary

logger = logging.getLogger(__name__)


class BreadcrumbMixin:
    """Добавляет в контекст путь к странице из ``crumbs`` или ``get_crumbs()``."""

    crumbs: tuple[Crumb, ...] = ()

    # Атрибуты представления, к которому подмешан слой, — для проверки типов.
    if TYPE_CHECKING:
        request: HttpRequest

    def get_crumbs(self) -> tuple[Crumb, ...]:
        """Вернуть звенья пути к текущей странице."""
        return self.crumbs

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Дополнить контекст путём к странице."""
        context = super().get_context_data(**kwargs)  # type: ignore[misc]
        context["breadcrumbs"] = build_breadcrumbs(self.request, *self.get_crumbs())
        return context


class HomeView(TemplateView):
    """Витрина: живая карта, вопросы с готовым ответом и главное о стране."""

    template_name = "core/home.html"

    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        response = super().get(request, *args, **kwargs)
        if request.headers.get("HX-Target") == showcase.LIVE_MAP_ID:
            query = request.GET.copy()
            live = (
                (response.context_data or {}).get("live")
                if isinstance(response, TemplateResponse)
                else None
            )
            if live and live.get("series"):
                query["series"] = live["series"].key
                if "year" in query:
                    query["year"] = str(live["year"])
            else:
                for field in ("series", "year", "lens", "split", "lensRegion", "display"):
                    query.pop(field, None)
            url = request.path + (f"?{query.urlencode()}" if query else "")
            if request.headers.get("HX-Trigger", "").startswith("atlas-"):
                url += "#atlas"
            response["HX-Push-Url"] = url
        if request.headers.get("HX-Target") == "pair" and request.GET.get("swap"):
            query = request.GET.copy()
            query.pop("swap")
            query["left"], query["right"] = query.get("right", ""), query.get("left", "")
            response["HX-Push-Url"] = f"{request.path}?{query.urlencode()}"
        return response

    def get_template_names(self) -> list[str]:
        """Смена показателя на живой карте отдаёт только фрагмент карты."""
        if self.request.headers.get("HX-Target") == "pair":
            return ["core/partials/_pair_update.html"]
        if self.request.headers.get("HX-Target") == showcase.LIVE_MAP_ID:
            return ["core/partials/_live_map.html"]
        return [self.template_name]

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Собрать данные витрины."""
        from apps.accounts.region import my_region

        context = super().get_context_data(**kwargs)
        context["page_title"] = _("Главная")
        context["structured_data"] = structured_data.site(self.request)
        context["break_count"] = SeriesBreak.objects.count()
        context["live_map_id"] = showcase.LIVE_MAP_ID
        # Первый экран ищет сам: поле поиска в шапке не повторяет его.
        context["hide_header_search"] = True
        context["search_examples"] = SEARCH_EXAMPLES

        try:
            choices = showcase.live_series()
            requested = self.request.GET.get("series")
            item = next((choice for choice in choices if choice.key == requested), None)
            display = self.request.GET.get("display", "")
            default_series = showcase.resolve_live_series(None)
            context["default_series"] = default_series
            if not item and display in showcase.REPORTS:
                item = default_series
            if not item and default_series and not requested:
                # При первом входе из карты округов начинаем с двух сопоставимых лет.
                frames = showcase.live_frames(default_series)
                cuts = {mark["year"] for mark in frames["breaks"]}
                for right, left in pairwise(reversed(frames["years"])):
                    if right == left + 1 and right not in cuts:
                        context["lens_start"] = left
                        context["lens_end"] = right
                        break
            region = my_region(self.request)
            context["live_choices"] = [
                {"series": choice, "active": item is not None and choice.key == item.key}
                for choice in choices
            ]
            target = self.request.headers.get("HX-Target")
            if target != showcase.LIVE_MAP_ID:
                context["pair_choices"] = showcase_pair.pair_series()
                context["pair"] = showcase_pair.comparison(
                    self.request.GET, context["pair_choices"], region.code if region else ""
                )
                pair = context["pair"] if self.request.GET.get("metric") else None
                context["questions"] = atlas.stories(
                    showcase.answered_questions(
                        region.code if region else None,
                        limit=None,
                        pair=tuple(row["code"] for row in pair["rows"]) if pair else (),
                        period=pair["year"] if pair else None,
                    ),
                    pair["item"].key if pair else "",
                )
            if target == "pair":
                return context
            context["live"] = (
                showcase.live_map(
                    item, self.request.GET.get("year"), region.code if region else None
                )
                if item
                else showcase.region_map()
            )
            if context["live"] and item:
                context["map_state"] = showcase.map_state(context["live"])
            if item and context["live"] and display in showcase.REPORTS:
                context["lens_end"] = context["live"]["year"]
                context["report"] = showcase.atlas_report(context["live"], display)
            if self.request.headers.get("HX-Target") == showcase.LIVE_MAP_ID:
                return context
            if context["live"]:
                context["route"] = atlas.itinerary(
                    context["live"]["state"],
                    region.code if region else "",
                    choices,
                    route=self.request.GET.get("route", "journey"),
                    place=self.request.GET.get("place", ""),
                )
            context["summary"] = warehouse_summary()
            context["my_region_brief"] = _my_region_brief(self.request)
            context["tiles"] = showcase.country_tiles()
            context["warehouse_ready"] = True
        except WarehouseNotBuiltError as error:
            logger.warning("Склад не собран: %s", error)
            context["warehouse_ready"] = False

        return context


def _my_region_brief(request: HttpRequest) -> dict[str, Any] | None:
    """Полоса «Мой регион» над живой картой: главное словами и последние месяцы."""
    from apps.accounts.region import my_region
    from apps.catalog.brief import BAND_NOW, region_brief

    region = my_region(request)
    if region is None:
        return None
    return region_brief(region, metrics=0, now=BAND_NOW)


@require_GET
def home_route(request: HttpRequest) -> JsonResponse:
    """Рейтинг для маршрута запрашивается только после выбора показателя."""
    item = next((s for s in showcase.live_series() if s.key == request.GET.get("series")), None)
    if not item:
        return JsonResponse({"error": "no series"}, status=404)
    try:
        return JsonResponse(atlas.ranking(item), json_dumps_params={"ensure_ascii": False})
    except WarehouseNotBuiltError:
        return JsonResponse({"error": "warehouse not built"}, status=503)


@require_GET
@never_cache
def home_sight(request: HttpRequest) -> JsonResponse:
    """Справка выбранной панорамы на языке маршрута."""
    code = request.GET.get("place", "")
    item = panoramas("en" if get_language() == "en" else "ru").get(code)
    if not item:
        return JsonResponse({"error": "unknown place"}, status=404)
    return JsonResponse(
        {"fact": item["fact"], "url": item["url"]}, json_dumps_params={"ensure_ascii": False}
    )


@require_GET
def home_frames(request: HttpRequest) -> JsonResponse:
    """
    Кадры живой карты по всем годам ряда для ползунка и воспроизведения.

    Адрес несёт отпечаток склада и набора, поэтому ответ кэшируется надолго.
    """
    try:
        item = series_descriptor(request.GET.get("series"))
        if item is None:
            return JsonResponse({"error": "no series"}, status=404)
        frames = showcase.live_frames(item)
    except WarehouseNotBuiltError:
        # Без склада кадров нет; сценарий оставит карту на встроенном годе.
        return JsonResponse({"error": "warehouse not built"}, status=503)
    payload = {
        "series": frames["series"],
        "years": frames["years"],
        "frames": frames["frames"],
    }
    if "basis" in request.GET:
        base = next((y for y in frames["years"] if str(y) == request.GET["basis"]), None)
        if base is None:
            return JsonResponse({"error": "no year"}, status=404)
        payload = {"scales": showcase.lens_scales(item, frames, base)}
    response = JsonResponse(
        payload,
        json_dumps_params={"ensure_ascii": False, "separators": (",", ":")},
    )
    patch_cache_control(response, public=True, max_age=showcase.FRAMES_MAX_AGE)
    return response


class AboutView(BreadcrumbMixin, TemplateView):
    """О проекте: назначение, первые шаги, обозначения, разделы, источник и реквизиты."""

    template_name = "core/about.html"

    def get_crumbs(self) -> tuple[Crumb, ...]:
        """Путь к странице."""
        return (Crumb(title=_("О проекте")),)

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Дополнить контекст сводкой о данных и перечнем разделов."""
        context = super().get_context_data(**kwargs)
        context["page_title"] = _("О проекте")
        context["sections"] = SITE_SECTIONS
        # Ссылки на каталоги и документы уже стоят в тексте.
        listed = {
            "catalog:territory-list",
            "catalog:indicator-list",
            "core:about",
            "core:terms",
            "core:privacy",
        }
        context["related_sections"] = [s for s in SITE_SECTIONS if s.url_name not in listed]
        try:
            context["summary"] = warehouse_summary()
        except WarehouseNotBuiltError:
            context["summary"] = None
        return context


class DocumentView(BreadcrumbMixin, TemplateView):
    """Документ о правилах сайта: редакция, сроки хранения и сведения, которые в нём названы."""

    title: Any = ""
    revision: date

    def get_crumbs(self) -> tuple[Crumb, ...]:
        """Путь к странице."""
        return (Crumb(title=self.title),)

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Дополнить контекст редакцией, сроками хранения и адресом сайта."""
        context = super().get_context_data(**kwargs)
        context["page_title"] = self.title
        context["revision"] = self.revision
        context["site_url"] = f"{self.request.scheme}://{self.request.get_host()}"
        context["session_days"] = settings.SESSION_COOKIE_AGE // (24 * 3600)
        context["backup_days"] = documents.backup_retention_days()
        context["access_log_days"] = documents.ACCESS_LOG_DAYS
        context["ticket_trace_days"] = documents.TICKET_TRACE_DAYS
        context["ticket_contact_days"] = documents.TICKET_CONTACT_DAYS
        context["destruction_days"] = documents.DESTRUCTION_DAYS
        context["lockout_hours"] = settings.AXES_COOLOFF_TIME
        context["unconfirmed_days"] = settings.PASSWORD_RESET_TIMEOUT // (24 * 3600)
        context["device_days"] = settings.DEVICE_COOKIE_AGE // (24 * 3600)
        context["upload_mb"] = settings.USERDATA_UPLOAD_MAX_BYTES // (1024 * 1024)
        context["table_limit"] = settings.USERDATA_MAX_DATASETS
        context["quota_mb"] = settings.USERDATA_QUOTA_BYTES // (1024 * 1024)
        context["error_tracking"] = bool(getattr(settings, "SENTRY_DSN", ""))
        return context


class TermsView(DocumentView):
    """Условия использования: источники и ссылка на них, расчёты, API, учётная запись."""

    template_name = "core/terms.html"
    title = _("Условия использования")
    revision = documents.TERMS_REVISION

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Дополнить контекст условиями источников и пределом программного интерфейса."""
        from apps.api.docs import anonymous_rate
        from apps.sources.collect import SOURCES

        context = super().get_context_data(**kwargs)
        english = get_language() == "en"
        context["source_terms"] = [
            {
                "title": module.title_en if english else module.title_ru,
                "publisher": module.publisher_en if english else module.publisher_ru,
                "licence": module.licence_en if english else module.licence_ru,
                "url": module.page_url,
            }
            for module in SOURCES.values()
        ]
        context["api_rate"] = anonymous_rate()
        return context


class PrivacyView(DocumentView):
    """Политика обработки персональных данных (ч. 2 ст. 18.1 152-ФЗ)."""

    template_name = "core/privacy.html"
    title = _("Политика обработки персональных данных")
    revision = documents.PRIVACY_REVISION


class ConsentView(DocumentView):
    """Текст согласия на обработку персональных данных, на который ссылаются флажки форм."""

    template_name = "core/consent.html"
    title = _("Согласие на обработку персональных данных")
    revision = documents.CONSENT_REVISION


# ---------------------------------------------------------------------------------------
# Куда сообщать об уязвимости
# ---------------------------------------------------------------------------------------

# На сколько вперёд объявляется срок действия сведений: RFC 9116 советует меньше года.
SECURITY_CONTACT_DAYS = 180


@require_GET
def security_txt(request: HttpRequest) -> HttpResponse:
    """
    Файл ``/.well-known/security.txt`` (RFC 9116): адрес для сообщений об уязвимостях.

    Срок действия отсчитывается от дня запроса: файл не устаревает между выпусками.
    """
    expires = (timezone.now() + timedelta(days=SECURITY_CONTACT_DAYS)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    origin = f"{request.scheme}://{request.get_host()}"
    lines = [
        f"Contact: mailto:{settings.PROJECT_AUTHOR_EMAIL}",
        f"Expires: {expires.strftime('%Y-%m-%dT%H:%M:%SZ')}",
        "Preferred-Languages: ru, en",
        f"Canonical: {origin}/.well-known/security.txt",
        f"Policy: {settings.PROJECT_REPOSITORY_URL}/security/policy",
    ]
    body = "".join(f"{line}\n" for line in lines)
    response = HttpResponse(body, content_type="text/plain; charset=utf-8")
    patch_cache_control(response, public=True, max_age=24 * 3600)
    return response


# ---------------------------------------------------------------------------------------
# Служебные проверки
# ---------------------------------------------------------------------------------------


@require_GET
@never_cache
def healthz(request: HttpRequest) -> HttpResponse:  # noqa: ARG001
    """Проверка живости процесса без обращения к внешним ресурсам (для Docker)."""
    return HttpResponse("ok", content_type="text/plain; charset=utf-8")


@require_GET
@never_cache
def readyz(request: HttpRequest) -> JsonResponse:  # noqa: ARG001
    """Проверка готовности: база данных, справочник территорий и собранный склад."""
    checks: dict[str, dict[str, Any]] = {}

    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except DatabaseError:
        logger.exception("Проверка соединения с базой не прошла")
        checks["database"] = {"ok": False}
        checks["reference"] = {"ok": False, "skipped": True}
    else:
        checks["database"] = {"ok": True}
        try:
            territory_count = Territory.objects.count()
        except DatabaseError:
            logger.exception("Не удалось прочитать справочник территорий")
            checks["reference"] = {"ok": False}
        else:
            checks["reference"] = {
                "ok": territory_count > 0,
                "territories": territory_count,
                "hint": None if territory_count else "Выполните: python manage.py seed_reference",
            }

    warehouse_exists = settings.DUCKDB_PATH.is_file()
    checks["warehouse"] = {
        "ok": warehouse_exists,
        "hint": None if warehouse_exists else "Выполните: python manage.py etl_build --full",
    }

    ready = all(check["ok"] for check in checks.values())
    return JsonResponse(
        {
            "ready": ready,
            "version": settings.PROJECT_VERSION,
            "build": settings.PROJECT_BUILD,
            "checks": checks,
        },
        status=200 if ready else 503,
        json_dumps_params={"ensure_ascii": False},
    )
