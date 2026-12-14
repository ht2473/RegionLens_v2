"""Проверка отсоединённой подписи описи и сертификата выпуска."""

from __future__ import annotations

import os
import shutil
import subprocess  # nosec B404 — проверка CMS через OpenSSL
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

DOCUMENT_SIGNING = x509.ObjectIdentifier("1.3.6.1.5.5.7.3.36")


def _openssl() -> str:
    if os.name == "nt":
        git = Path(os.environ["PROGRAMFILES"]) / "Git/usr/bin/openssl.exe"
        if git.is_file():
            return str(git)
    binary = shutil.which("openssl")
    if not binary:
        raise ValueError("Для проверки выпуска нужен OpenSSL 3")
    return binary


def _cms(signature: bytes, folder: Path, *options: str) -> bytes:
    return subprocess.run(  # noqa: S603  # nosec B603 — параметры заданы в модуле, подпись в stdin
        [_openssl(), "cms", "-inform", "DER", *options],
        input=signature,
        cwd=folder,
        capture_output=True,
        timeout=5,
        check=True,
    ).stdout


def _signer(payload: bytes, signature: bytes, root: x509.Certificate) -> x509.Certificate:
    """Получить сертификат фактического подписанта проверенного содержимого."""
    with TemporaryDirectory() as work:
        folder = Path(work)
        # При чтении DER OpenSSL останавливается после первого объекта.
        if _cms(signature, folder, "-cmsout", "-outform", "DER") != signature:
            raise ValueError("Нарушена структура подписи выпуска")
        (folder / "root.pem").write_bytes(root.public_bytes(serialization.Encoding.PEM))
        (folder / "content").write_bytes(payload)
        # У CMS по умолчанию назначение S/MIME. Подпись документов проверяется отдельно.
        content = _cms(
            signature,
            folder,
            "-verify",
            "-verify_retcode",
            "-binary",
            "-content",
            "content",
            "-signer",
            "signer.pem",
            "-purpose",
            "any",
            "-CAfile",
            "root.pem",
            "-no-CApath",
            "-no-CAstore",
            "-auth_level",
            "3",
            "-verify_depth",
            "0",
            "-check_ss_sig",
        )
        if content != payload:
            raise ValueError("Подписано другое содержимое")
        (signer,) = x509.load_pem_x509_certificates((folder / "signer.pem").read_bytes())
        return signer


@lru_cache(maxsize=4)
def _validity(
    payload: bytes, signature: bytes, authority: bytes, revoked: bytes, root_id: str
) -> tuple[datetime, datetime]:
    (root,) = x509.load_pem_x509_certificates(authority)
    key = root.public_key()
    usage = root.extensions.get_extension_for_class(x509.KeyUsage).value
    if (
        root.fingerprint(hashes.SHA256()).hex() != root_id
        or not root.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
        or not usage.key_cert_sign
        or not usage.crl_sign
        or not isinstance(key, ec.EllipticCurvePublicKey)
        or not isinstance(key.curve, ec.SECP256R1)
    ):
        raise ValueError("Корневой сертификат не совпадает с доверенным")
    crl = x509.load_pem_x509_crl(revoked)
    if crl.issuer != root.subject or not crl.is_signature_valid(key) or not crl.next_update_utc:
        raise ValueError("Список отзыва недействителен")
    signer = _signer(payload, signature, root)
    signer.verify_directly_issued_by(root)
    public = signer.public_key()
    extensions = signer.extensions
    if (
        not isinstance(public, ec.EllipticCurvePublicKey)
        or not isinstance(public.curve, ec.SECP256R1)
        or extensions.get_extension_for_class(x509.BasicConstraints).value.ca
        or not extensions.get_extension_for_class(x509.KeyUsage).value.digital_signature
        or DOCUMENT_SIGNING not in extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        or crl.get_revoked_certificate_by_serial_number(signer.serial_number) is not None
    ):
        raise ValueError("Сертификат не разрешает подпись выпуска или отозван")
    return (
        max(crl.last_update_utc, signer.not_valid_before_utc, root.not_valid_before_utc),
        min(crl.next_update_utc, signer.not_valid_after_utc, root.not_valid_after_utc),
    )


def verify(files: dict[str, bytes], root_id: str) -> datetime:
    """Сроки проверяются на каждое обращение, в том числе при совпадении байтов."""
    try:
        start, end = _validity(
            files["release.json"],
            files["release.p7s"],
            files["root.crt"],
            files["revoked.crl"],
            root_id,
        )
    except (
        subprocess.SubprocessError,
        OSError,
        InvalidSignature,
        UnsupportedAlgorithm,
        x509.ExtensionNotFound,
        x509.DuplicateExtension,
        x509.UnsupportedGeneralNameType,
    ) as error:
        raise ValueError("Подпись выпуска не подтверждена") from error
    if not start <= datetime.now(UTC) < end:
        raise ValueError("Проверьте сроки сертификатов и списка отзыва")
    return end
