"""Выпускать подтверждение на машине подготовки архива."""

from __future__ import annotations

import hashlib
import json
import os
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import pkcs7
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.attest import release


class Command(BaseCommand):
    help = "Подписать опись и список доверенных ключей для отдельного выпуска"

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--authority", type=Path, required=True)
        parser.add_argument("--signer", type=Path, required=True)
        parser.add_argument("--output", type=Path, required=True)
        parser.add_argument("--allow-key", action="append", default=[])
        parser.add_argument("--revoke-key", action="append", default=[])

    def handle(self, *args: Any, **options: Any) -> None:  # noqa: ARG002
        authority = options["authority"]
        signer = options["signer"]
        output = options["output"]
        passphrase = os.environ.get("RELEASE_PASSPHRASE")
        if not options["allow_key"] and not options["revoke_key"]:
            raise CommandError("Укажите доверенные или отзываемые ключи выдачи")
        if not passphrase:
            raise CommandError("Для выпуска нужен зашифрованный ключ и RELEASE_PASSPHRASE")
        if output.exists():
            raise CommandError("Выберите новый каталог для выпуска")
        try:
            (root,) = x509.load_pem_x509_certificates((authority / "root.crt").read_bytes())
            root_id = root.fingerprint(hashes.SHA256()).hex()
            (certificate,) = x509.load_pem_x509_certificates((signer / "signer.crt").read_bytes())
            key = serialization.load_pem_private_key(
                (signer / "signer.key").read_bytes(), passphrase.encode()
            )
            if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(
                key.curve, ec.SECP256R1
            ):
                raise ValueError("Для выпуска нужен ключ ECDSA P-256")
            crl = (authority / "crl.pem").read_bytes()
            data = {
                "schema": release.SCHEMA,
                "sources": release.sources(Path(settings.SOURCE_PARQUET_PATH)),
                "keys": sorted(set(options["allow_key"]) - set(options["revoke_key"])),
                "revoked": sorted(set(options["revoke_key"])),
                "crl_sha256": hashlib.sha256(crl).hexdigest(),
            }
            payload = (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()
            digest = hashlib.sha256(payload).hexdigest()
            with TemporaryDirectory(dir=output.parent) as temp:
                stage = Path(temp) / "release"
                stage.mkdir()
                (stage / "root.crt").write_bytes(root.public_bytes(serialization.Encoding.PEM))
                (stage / "revoked.crl").write_bytes(crl)
                (stage / "release.json").write_bytes(payload)
                signature = (
                    pkcs7.PKCS7SignatureBuilder()
                    .set_data(payload)
                    .add_signer(certificate, key, hashes.SHA256())
                    .sign(
                        serialization.Encoding.DER,
                        [
                            pkcs7.PKCS7Options.Binary,
                            pkcs7.PKCS7Options.DetachedSignature,
                            pkcs7.PKCS7Options.NoCapabilities,
                        ],
                    )
                )
                (stage / "release.p7s").write_bytes(signature)
                checked = release.read(stage, root_id, digest)
                stage.rename(output)
        except (UnsupportedAlgorithm, ValueError, OSError, TypeError, KeyError) as error:
            raise CommandError("Не удалось подписать выпуск и проверить его") from error
        self.stdout.write(f"ATTEST_ROOT_SHA256={root_id}")
        self.stdout.write(f"ATTEST_RELEASE_SHA256={digest}")
        self.stdout.write(f"Обновить до {checked.valid_until:%d.%m.%Y %H:%M} UTC")
