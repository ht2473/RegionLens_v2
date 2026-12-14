"""Служба подписывает сведения о выдаче. Содержимое файла остаётся у получателя."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime
from typing import Any

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from django.conf import settings
from django.db import DatabaseError, transaction
from django.http import HttpResponse

from . import keys, release
from .models import IssuedDocument

logger = logging.getLogger(__name__)


def receipt_bytes(
    record: IssuedDocument,
    key_id: str,
    issued: str,
    version: str,
    calculation: dict[str, Any] | None = None,
) -> bytes:
    fields: dict[str, Any] = {
        "schema": "regionlens.export.v1",
        "application": "RegionLens",
        "version": version,
        "issued_utc": issued,
        "kind": record.kind,
        "format": record.export_format,
        "dataset": record.dataset_version,
        "bytes": record.size,
        "sha256": record.sha256,
        "key_sha256": key_id,
        "algorithm": "Ed25519",
    }
    if calculation is not None:
        fields["schema"] = "regionlens.export.v2"
        fields["calculation"] = calculation
    return (json.dumps(fields, sort_keys=True, indent=2) + "\n").encode()


def verify(record: IssuedDocument) -> tuple[Ed25519PublicKey, datetime, str]:
    """Проверить подпись и связь записи реестра с подписанными полями."""
    if not record.receipt:
        raise ValueError("Нет сведений о выдаче")
    data = json.loads(bytes(record.receipt))
    if not isinstance(data, dict):
        raise InvalidSignature
    identifier = data["key_sha256"]
    public = keys.trusted(identifier)
    public.verify(bytes(record.signature), bytes(record.receipt))
    if (
        receipt_bytes(
            record, identifier, data["issued_utc"], data["version"], data.get("calculation")
        )
        != record.receipt
    ):
        raise InvalidSignature
    return public, datetime.fromisoformat(data["issued_utc"]), data["version"]


def issue(
    payload: bytes, kind: str, export_format: str, calculation: dict[str, Any] | None = None
) -> IssuedDocument:
    from apps.catalog.versions import current_version_code

    digest = hashlib.sha256(payload).hexdigest()
    existing = IssuedDocument.objects.filter(sha256=digest).first()
    if existing is not None:
        verify(existing)
        return existing
    private = keys.signer()
    identifier = keys.fingerprint(private.public_key())
    record = IssuedDocument(
        sha256=digest,
        size=len(payload),
        kind=kind,
        export_format=export_format,
        dataset_version=current_version_code()
        if kind in {"territory", "ranking", "series"}
        else "",
    )
    passport: dict[str, Any] | None = None
    approved = release.check()
    if approved:
        passport = {"release_sha256": approved.digest}
        if kind in {"territory", "ranking", "series", "monthly"}:
            passport.update(
                warehouse_sha256=release.warehouse_digest(), parameters=calculation or {}
            )
    record.receipt = receipt_bytes(
        record,
        identifier,
        datetime.now(UTC).isoformat(timespec="seconds"),
        settings.PROJECT_VERSION,
        passport,
    )
    record.signature = private.sign(record.receipt)
    saved, _ = IssuedDocument.objects.get_or_create(
        sha256=digest,
        defaults={
            "size": record.size,
            "kind": kind,
            "export_format": export_format,
            "dataset_version": record.dataset_version,
            "signature": record.signature,
            "receipt": record.receipt,
        },
    )
    verify(saved)
    return saved


def attest_response(
    response: HttpResponse,
    *,
    kind: str,
    export_format: str,
    calculation: dict[str, Any] | None = None,
) -> None:
    """Сбой службы не должен лишать пользователя готового файла."""
    response["X-RegionLens-Receipt"] = "unavailable"
    try:
        if not keys.configured():
            return
        with transaction.atomic():
            record = issue(response.content, kind, export_format, calculation)
        response["X-RegionLens-SHA256"] = record.sha256
        response["X-RegionLens-Receipt"] = "signed"
    except (
        DatabaseError,
        OSError,
        InvalidSignature,
        UnsupportedAlgorithm,
        ValueError,
        TypeError,
        KeyError,
    ):
        logger.exception("Не удалось подписать сведения о выдаче")
