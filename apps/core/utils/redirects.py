"""Проверка адреса возврата, пришедшего от клиента."""

from __future__ import annotations

import re

from django.http import HttpRequest
from django.utils.http import url_has_allowed_host_and_scheme


def local_path(request: HttpRequest, candidate: str, fallback: str = "") -> str:
    """Разрешён только путь от корня сайта с одним начальным слешем."""
    if not re.fullmatch(r"/(?!/)[^\x00-\x1f\x7f\\]*", candidate):
        return fallback
    if not url_has_allowed_host_and_scheme(
        candidate, allowed_hosts=set(), require_https=request.is_secure()
    ):
        return fallback
    return candidate


def is_local_path(request: HttpRequest, candidate: str) -> bool:
    return bool(local_path(request, candidate))


def safe_back(request: HttpRequest, fallback: str, field: str = "back") -> str:
    """
    Вернуть адрес возврата из поля ``field``, если он ведёт на этот же сайт, иначе ``fallback``.

    Без проверки ссылка с ``?back=https://чужой.сайт`` делала бы сайт перенаправителем.
    """
    candidate = request.POST.get(field) or request.GET.get(field) or ""
    return local_path(request, candidate, fallback)
