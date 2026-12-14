"""Проверка файла по контрольной сумме."""

from __future__ import annotations

import io
import json
import re
from zipfile import ZipFile

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from django.db import DatabaseError
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils.translation import gettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.core.navigation import Crumb, build_breadcrumbs
from apps.core.throttle import allow

from . import keys, release
from .models import IssuedDocument
from .services import verify


@require_http_methods(["GET"])
def public_key(_request: HttpRequest, identifier: str) -> HttpResponse:
    """Выдать открытый ключ по отпечатку из подписанной записи."""
    try:
        key = keys.trusted(identifier)
    except (ValueError, TypeError, OSError, UnsupportedAlgorithm) as error:
        raise Http404 from error
    return HttpResponse(
        key.public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        ),
        content_type="application/x-pem-file",
        headers={"Content-Disposition": 'attachment; filename="regionlens.pem"'},
    )


@never_cache
@require_http_methods(["GET", "POST"])
def check_file(request: HttpRequest) -> HttpResponse:
    title = gettext("Проверить файл")
    context: dict[str, object] = {
        "page_title": title,
        "breadcrumbs": build_breadcrumbs(request, Crumb(title=title)),
    }
    if request.method == "POST":
        digest = request.POST.get("sha256", "").strip().lower()
        if not allow(request, "verify-document", limit=60, window=600):
            context["status"] = "limit"
        elif not re.fullmatch("[0-9a-f]{64}", digest):
            context["status"] = "invalid"
        else:
            context["digest"] = digest
            try:
                record = IssuedDocument.objects.filter(sha256=digest).first()
                if record is None:
                    context["status"] = "unknown" if keys.configured() else "unavailable"
                else:
                    public, issued, version = verify(record)
                    assert record.receipt is not None
                    passport = json.loads(bytes(record.receipt)).get("calculation", {})
                    approved = release.current()
                    matches = approved is not None and approved.digest == passport.get(
                        "release_sha256"
                    )
                    if "download" in request.POST:
                        buffer = io.BytesIO()
                        with ZipFile(buffer, "w") as archive:
                            if approved and matches:
                                for name, content in approved.files.items():
                                    archive.writestr(name, content)
                            archive.writestr("receipt.json", bytes(record.receipt))
                            archive.writestr("receipt.sig", bytes(record.signature))
                            archive.writestr(
                                "public.pem",
                                public.public_bytes(
                                    serialization.Encoding.PEM,
                                    serialization.PublicFormat.SubjectPublicKeyInfo,
                                ),
                            )
                        return HttpResponse(
                            buffer.getvalue(),
                            content_type="application/zip",
                            headers={"Content-Disposition": 'attachment; filename="receipt.zip"'},
                        )
                    context.update(
                        status="verified",
                        passport=passport,
                        current_release=matches,
                        record=record,
                        issued=issued,
                        version=version,
                        key_id=keys.fingerprint(public),
                    )
            except OSError, DatabaseError, UnsupportedAlgorithm:
                context["status"] = "unavailable"
            except InvalidSignature, ValueError, KeyError, TypeError:
                context["status"] = "failed"
    return render(request, "attest/verify.html", context)
