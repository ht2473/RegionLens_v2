"""Независимая сверка файла с подписанным подтверждением выдачи."""

from __future__ import annotations

import json
import zlib
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from zipfile import BadZipFile, ZipFile

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from django.core.management.base import BaseCommand, CommandError

from apps.attest import keys, release

MAX_PART = 1024 * 1024


def _part(bundle: ZipFile, name: str) -> bytes:
    with bundle.open(name) as part:
        content = part.read(MAX_PART + 1)
    if len(content) > MAX_PART:
        raise ValueError("Слишком большой файл подтверждения")
    return content


def verify_bundle(document: Path, receipt: Path, root_id: str, release_id: str) -> None:
    with ZipFile(receipt) as bundle, TemporaryDirectory() as temp:
        directory = Path(temp)
        for name in release.FILES:
            (directory / name).write_bytes(_part(bundle, name))
        approved = release.read(directory, root_id, release_id)
        key = serialization.load_pem_public_key(_part(bundle, "public.pem"))
        if not isinstance(key, Ed25519PublicKey):
            raise InvalidSignature
        identifier = keys.fingerprint(key)
        approved.accept(identifier)
        payload = _part(bundle, "receipt.json")
        key.verify(_part(bundle, "receipt.sig"), payload)
        data = json.loads(payload)
        if (
            data["schema"] != "regionlens.export.v2"
            or data["application"] != "RegionLens"
            or data["algorithm"] != "Ed25519"
            or data["key_sha256"] != identifier
            or data["calculation"]["release_sha256"] != approved.digest
            or data["bytes"] != document.stat().st_size
            or data["sha256"] != release.sha256(document)
        ):
            raise InvalidSignature


class Command(BaseCommand):
    help = "Проверить выгрузку и ZIP по заранее известным отпечаткам корня и выпуска"
    requires_system_checks: list[str] = []

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("document", type=Path)
        parser.add_argument("receipt", type=Path)
        parser.add_argument("--root-sha256", required=True)
        parser.add_argument("--release-sha256", required=True)

    def handle(self, *args: Any, **options: Any) -> None:  # noqa: ARG002
        try:
            verify_bundle(
                options["document"],
                options["receipt"],
                options["root_sha256"],
                options["release_sha256"],
            )
        except (
            InvalidSignature,
            UnsupportedAlgorithm,
            BadZipFile,
            zlib.error,
            KeyError,
            ValueError,
            TypeError,
            OSError,
            RuntimeError,
            EOFError,
        ) as error:
            raise CommandError("Не удалось подтвердить файл и подпись выпуска") from error
        self.stdout.write(
            self.style.SUCCESS("Подписи выпуска и выдачи подтверждены. Файл совпадает с выгрузкой.")
        )
