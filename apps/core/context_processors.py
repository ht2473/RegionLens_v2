"""Процессоры контекста шаблонов."""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.http import HttpRequest
from django.utils import timezone
from django.utils.functional import SimpleLazyObject
from django.utils.translation import get_language, gettext
from django.utils.translation import gettext_lazy as _

# Переводимые строки из настроек: перечислены здесь, чтобы попасть в каталог сообщений.
TRANSLATABLE_SETTINGS = (
    _("Анализ и визуализация социально-экономических показателей регионов России"),
    _("Веб-приложение для анализа и визуализации социально-экономических показателей регионов РФ"),
    _("Росстат"),
)

# Общедоступные страницы с заголовком, не зависящим от учётной записи.
PUBLIC_RECENT_VIEWS = frozenset(
    {
        "analytics:convergence",
        "analytics:correlation",
        "analytics:index",
        "analytics:index-builder",
        "analytics:inequality",
        "analytics:revisions",
        "analytics:spatial",
        "catalog:indicator-list",
        "catalog:series-detail",
        "catalog:sources",
        "catalog:territory-detail",
        "catalog:territory-list",
        "compare:index",
        "content:glossary",
        "content:methodology",
        "core:about",
        "core:privacy",
        "core:terms",
        "maps:choropleth",
        "rankings:index",
        "surface:distribution",
        "surface:table",
    }
)


def project_metadata(request: HttpRequest) -> dict[str, Any]:
    """Добавить в контекст шаблона сведения о проекте, авторе и источнике данных."""
    english = get_language() == "en"
    # Страница 400 может понадобиться до выполнения AuthenticationMiddleware.
    user = getattr(request, "user", None)
    can_view = not settings.PRIVATE_SHOWCASE or (user is not None and user.is_authenticated)
    return {
        "private_showcase": settings.PRIVATE_SHOWCASE,
        "can_view_showcase": can_view,
        "remember_public_page": (
            not settings.PRIVATE_SHOWCASE
            and request.resolver_match is not None
            and request.resolver_match.view_name in PUBLIC_RECENT_VIEWS
            and request.method == "GET"
            and not request.GET
        ),
        "project": {
            "name": settings.PROJECT_NAME,
            "tagline": gettext(settings.PROJECT_TAGLINE),
            "version": settings.PROJECT_VERSION,
            # На английских страницах — имя латиницей, иначе — полное русское.
            "author": settings.PROJECT_AUTHOR_EN if english else settings.PROJECT_AUTHOR,
            "author_lang": "en" if english else "ru",
            "author_short": settings.PROJECT_AUTHOR_SHORT,
            "author_email": settings.PROJECT_AUTHOR_EMAIL,
            "thesis_title": gettext(settings.PROJECT_THESIS_TITLE),
            "repository_url": settings.PROJECT_REPOSITORY_URL,
            "current_year": timezone.now().year,
        },
        "data_source": {
            # Ссылка на источник — по оригинальному названию; в тексте — на языке страницы.
            "title": settings.DATA_SOURCE_TITLE,
            "title_local": settings.DATA_SOURCE_TITLE_EN if english else settings.DATA_SOURCE_TITLE,
            "title_is_translated": english,
            "origin": gettext(settings.DATA_SOURCE_ORIGIN),
            "processor": settings.DATA_SOURCE_PROCESSOR,
            "url": settings.DATA_SOURCE_URL,
            "doi": settings.DATA_SOURCE_DOI,
            "license": settings.DATA_SOURCE_LICENSE,
            "version": SimpleLazyObject(_dataset_version),
        },
    }


def _dataset_version() -> str:
    """Версия набора — запрос к базе только если шаблон её выводит."""
    from apps.catalog.versions import current_version_code

    return current_version_code()
