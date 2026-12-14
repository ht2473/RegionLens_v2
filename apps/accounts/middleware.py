"""Доступ к витрине и отметка знакомого браузера."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.core import signing
from django.http import HttpRequest, HttpResponse, HttpResponseNotFound, JsonResponse
from django.urls import reverse
from django.utils.cache import add_never_cache_headers

from .invitations import has_invitation_session
from .security import DEVICE_COOKIE, DEVICE_SALT

PUBLIC_VIEWS = frozenset(
    {
        "accounts:login",
        "accounts:login-code",
        "accounts:accept-invitation",
        "accounts:password-reset",
        "accounts:password-reset-done",
        "accounts:password-reset-confirm",
        "accounts:password-reset-complete",
        "healthz",
        "readyz",
        "security-txt",
        "set_language",
    }
)
INVITATION_DOCUMENT_VIEWS = frozenset({"core:consent", "core:privacy", "core:terms"})
CLOSED_VIEWS = frozenset(
    {
        "accounts:register",
        "accounts:register-done",
        "accounts:register-confirm",
        "django.contrib.sitemaps.views.sitemap",
    }
)


class ShowcaseAccessMiddleware:
    """Проверить сеанс на всех маршрутах закрытой витрины."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        if settings.PRIVATE_SHOWCASE:
            response["X-Robots-Tag"] = "noindex, nofollow"
            add_never_cache_headers(response)
        return response

    def process_view(
        self,
        request: HttpRequest,
        _view: Callable[..., HttpResponse],
        _args: tuple[Any, ...],
        _kwargs: dict[str, Any],
    ) -> HttpResponse | None:
        """Разрешить публичные служебные страницы и шаги входа."""
        match = request.resolver_match
        if not settings.PRIVATE_SHOWCASE or match is None:
            return None
        if match.view_name in CLOSED_VIEWS:
            return HttpResponseNotFound()
        if match.view_name == "robots":
            return HttpResponse("User-agent: *\nDisallow: /\n", content_type="text/plain")
        if (
            match.view_name in PUBLIC_VIEWS
            or request.user.is_authenticated
            or (match.view_name in INVITATION_DOCUMENT_VIEWS and has_invitation_session(request))
        ):
            return None
        if match.app_names[:1] == ["api"]:
            return JsonResponse({"detail": "Authentication required."}, status=403)
        target = redirect_to_login(request.get_full_path(), reverse("accounts:login"))
        return (
            HttpResponse(status=200, headers={"HX-Redirect": target["Location"]})
            if request.headers.get("HX-Request")
            else target
        )


class DeviceCookieMiddleware:
    """
    Поставить подписанную отметку браузеру, из которого только что вошли.

    Отметку готовит обработчик сигнала входа (``security.remember_device``); здесь она
    попадает в ответ. Что она даёт — в ``apps/accounts/security.py``.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        """Отдать ответ, добавив отметку после входа."""
        response = self.get_response(request)
        mark = getattr(request, "device_mark", "")
        if mark:
            response.set_cookie(
                DEVICE_COOKIE,
                signing.dumps(mark, salt=DEVICE_SALT),
                max_age=settings.DEVICE_COOKIE_AGE,
                secure=settings.SESSION_COOKIE_SECURE,
                httponly=True,
                samesite="Lax",
            )
        return response
