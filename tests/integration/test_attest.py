"""Проверка выдачи без передачи исходного файла и личных сведений на страницу проверки."""

from __future__ import annotations

import hashlib
import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.http import HttpResponse
from django.urls import reverse

from apps.attest import keys, services
from apps.attest.models import IssuedDocument
from apps.exports.reports.base import profile_name, project_credit

pytestmark = [pytest.mark.integration, pytest.mark.django_db]


@pytest.fixture
def signing(tmp_path: Path, settings: Any) -> Ed25519PrivateKey:
    settings.ATTEST_DIR = tmp_path
    key = Ed25519PrivateKey.generate()
    (tmp_path / "signer.pem").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    public = key.public_key()
    (tmp_path / f"{keys.fingerprint(public)}.pub").write_bytes(
        public.public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    return key


def test_trusted_key_must_match_file_name(signing: Ed25519PrivateKey, tmp_path: Path) -> None:
    public = signing.public_key()
    identifier = keys.fingerprint(public)
    assert keys.trusted(identifier) == public
    other = keys.fingerprint(Ed25519PrivateKey.generate().public_key())
    with pytest.raises(ValueError):
        keys.trusted(other)
    (tmp_path / f"{identifier}.pub").rename(tmp_path / f"{other}.pub")
    with pytest.raises(ValueError):
        keys.trusted(other)


def test_receipt(client: Any, signing: Ed25519PrivateKey) -> None:
    from apps.dashboard.selectors import system_health

    assert system_health()["receipts"]["ok"]
    original = b"study data"
    record = services.issue(original, "study", "xlsx")
    assert services.issue(original, "study", "xlsx").pk == record.pk
    url = reverse("attest:verify")
    params = {"sha256": hashlib.sha256(original).hexdigest()}
    assert client.post(url, params).context["status"] == "verified"
    changed = {"sha256": hashlib.sha256(original + b".").hexdigest()}
    assert client.post(url, changed).context["status"] == "unknown"
    assert client.post(url, {"sha256": "bad"}).context["status"] == "invalid"
    response = client.post(url, {**params, "download": "yes"})
    with ZipFile(io.BytesIO(response.content)) as archive:
        data = archive.read("receipt.json")
        signing.public_key().verify(archive.read("receipt.sig"), data)
        assert json.loads(data)["sha256"] == params["sha256"]
        assert original not in data
        identifier = json.loads(data)["key_sha256"]
        key_url = reverse("attest:public-key", args=[identifier])
        assert client.get(key_url).content == archive.read("public.pem")
        assert client.get(reverse("attest:public-key", args=["signer"])).status_code == 404
    record.kind = "ranking"
    record.save()
    assert client.post(url, params).context["status"] == "failed"
    record.kind = "study"
    record.signature = b"broken"
    record.save()
    assert client.post(url, params).context["status"] == "failed"


def test_file_without_key(settings: Any, tmp_path: Path) -> None:
    settings.ATTEST_DIR = tmp_path
    response = HttpResponse(b"data")
    services.attest_response(response, kind="study", export_format="html")
    assert response.content == b"data"
    assert "X-RegionLens-SHA256" not in response
    assert response["X-RegionLens-Receipt"] == "unavailable"
    assert not IssuedDocument.objects.exists()


def test_credit_uses_downloader_and_omits_email() -> None:
    from apps.accounts.models import User

    user = User(full_name="Иванов Пётр Сергеевич", email="example@example.org")
    credit = project_credit(profile_name(user))
    assert "Иванов П. С." in credit and user.email not in credit
    assert profile_name(None) == ""


DOCUMENT_SIGNING = x509.ObjectIdentifier("1.3.6.1.5.5.7.3.36")


def _certificate(
    key: ec.EllipticCurvePrivateKey,
    issuer: ec.EllipticCurvePrivateKey,
    purpose: x509.ObjectIdentifier = DOCUMENT_SIGNING,
) -> x509.Certificate:
    now = datetime.now(UTC)
    ca = key is issuer
    root = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Root")])
    signer = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Release")])
    builder = (
        x509.CertificateBuilder()
        .subject_name(root if ca else signer)
        .issuer_name(root)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=100))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(not ca, False, False, False, False, ca, ca, False, False),
            critical=True,
        )
    )
    if not ca:
        builder = builder.add_extension(x509.ExtendedKeyUsage([purpose]), critical=False)
    return builder.sign(issuer, hashes.SHA256())


def _crl(
    issuer: ec.EllipticCurvePrivateKey,
    revoked: int | None = None,
    offset: int = 0,
) -> bytes:
    now = datetime.now(UTC) + timedelta(days=offset)
    builder = (
        x509.CertificateRevocationListBuilder()
        .issuer_name(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Root")]))
        .last_update(now)
        .next_update(now + timedelta(days=90))
    )
    if revoked:
        builder = builder.add_revoked_certificate(
            x509.RevokedCertificateBuilder().serial_number(revoked).revocation_date(now).build()
        )
    return builder.sign(issuer, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)


@pytest.fixture
def signed_release(
    tmp_path: Path, settings: Any, signing: Ed25519PrivateKey, monkeypatch: pytest.MonkeyPatch
) -> dict[str, Any]:
    import secrets

    from django.core.management import call_command

    from apps.attest import release
    from apps.dashboard.selectors import system_health
    from apps.sources import archive

    settings.SOURCE_ARCHIVE_DIR = tmp_path / "archive"
    settings.SOURCE_PARQUET_PATH = tmp_path / "source"
    settings.DUCKDB_PATH = tmp_path / "warehouse"
    settings.SOURCE_PARQUET_PATH.write_bytes(b"input")
    settings.DUCKDB_PATH.write_bytes(b"warehouse")
    item, _ = archive.store("test", "sample.csv", b"data")
    old = services.issue(b"old", "study", "xlsx")
    issuer = ec.generate_private_key(ec.SECP256R1())
    private = ec.generate_private_key(ec.SECP256R1())
    root = _certificate(issuer, issuer)
    signer = _certificate(private, issuer)
    (tmp_path / "root.crt").write_bytes(root.public_bytes(serialization.Encoding.PEM))
    (tmp_path / "signer.crt").write_bytes(signer.public_bytes(serialization.Encoding.PEM))
    phrase = secrets.token_urlsafe(32)
    monkeypatch.setenv("RELEASE_PASSPHRASE", phrase)
    (tmp_path / "signer.key").write_bytes(
        private.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(phrase.encode()),
        )
    )
    (tmp_path / "crl.pem").write_bytes(_crl(issuer))
    key = keys.fingerprint(signing.public_key())
    args = [
        "seal_sources",
        "--authority",
        str(tmp_path),
        "--signer",
        str(tmp_path),
        "--allow-key",
        key,
    ]
    output = tmp_path / "release"
    call_command(*args, "--output", str(output))
    settings.ATTEST_RELEASE_DIR = output
    settings.ATTEST_ROOT_SHA256 = root.fingerprint(hashes.SHA256()).hex()
    settings.ATTEST_RELEASE_SHA256 = release.sha256(output / "release.json")
    assert release.check()
    assert system_health()["sources"]["ok"]
    assert services.verify(old)
    return {
        "signer": signer,
        "root": root,
        "issuer": issuer,
        "private": private,
        "args": args,
        "item": item,
        "key": key,
        "directory": output,
        "old": old,
    }


def test_calculation_passport(
    signed_release: dict[str, Any], client: Any, tmp_path: Path, settings: Any
) -> None:
    from django.core.management import call_command
    from django.core.management.base import CommandError

    from apps.attest import release

    output = signed_release["directory"]
    record = services.issue(b"report", "ranking", "csv", {"year": 2024, "base": 2023})
    url = reverse("attest:verify")
    query = {"sha256": record.sha256}
    result = client.post(url, query)
    assert result.context["passport"]["parameters"] == {"year": 2024, "base": 2023}
    assert result.context["current_release"]
    receipt = tmp_path / "receipt.zip"
    receipt.write_bytes(client.post(url, {**query, "download": "yes"}).content)
    document = tmp_path / "report.csv"
    document.write_bytes(b"report")
    args = [
        "verify_receipt",
        str(document),
        str(receipt),
        "--root-sha256",
        settings.ATTEST_ROOT_SHA256,
        "--release-sha256",
        settings.ATTEST_RELEASE_SHA256,
    ]
    call_command(*args)
    document.write_bytes(b"change")
    with pytest.raises(CommandError):
        call_command(*args)
    with ZipFile(receipt) as bundle:
        for name in release.FILES:
            assert bundle.read(name) == (output / name).read_bytes()
        assert b"signer.key" not in bundle.read("receipt.json")
    hidden = services.issue(b"my data", "custom", "html", {"series": "sensitive"})
    assert b"sensitive" not in bytes(hidden.receipt)


def test_cached_release_expires(
    signed_release: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    from apps.attest import cms, release

    valid = release.check()
    assert valid is not None
    clock = Mock()
    clock.now.return_value = valid.valid_until
    monkeypatch.setattr(cms, "datetime", clock)
    with pytest.raises(ValueError):
        release.current()


def test_invalid_sources(signed_release: dict[str, Any], settings: Any) -> None:
    from django.core.management import call_command
    from django.core.management.base import CommandError

    from apps.attest import release
    from apps.warehouse.etl.pipeline import EtlError, Pipeline

    root = signed_release["root"]
    output = signed_release["directory"]
    item = signed_release["item"]
    settings.ATTEST_ROOT_SHA256 = "0" * 64
    with pytest.raises(ValueError):
        release.check()
    settings.ATTEST_ROOT_SHA256 = root.fingerprint(hashes.SHA256()).hex()
    sig = output / "release.p7s"
    raw = sig.read_bytes()
    sig.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    with pytest.raises(ValueError):
        release.check()
    sig.write_bytes(raw + b"\x00")
    with pytest.raises(ValueError):
        release.check()
    sig.write_bytes(raw)
    settings.SOURCE_PARQUET_PATH.write_bytes(b"new")
    with pytest.raises(EtlError):
        Pipeline().build()
    assert settings.DUCKDB_PATH.read_bytes() == b"warehouse"
    settings.SOURCE_PARQUET_PATH.write_bytes(b"input")
    item.absolute_path.chmod(0o600)
    item.absolute_path.write_bytes(b"edit")
    with pytest.raises(CommandError):
        call_command("collect", "--verify")
    with pytest.raises(ValueError):
        services.issue(b"new", "ranking", "csv")


def test_revocation(
    signed_release: dict[str, Any], settings: Any, client: Any, tmp_path: Path
) -> None:
    from django.core.management import call_command
    from django.core.management.base import CommandError

    from apps.attest import release

    args = signed_release["args"]
    key = signed_release["key"]
    signer = signed_release["signer"]
    url = reverse("attest:verify")
    query = {"sha256": signed_release["old"].sha256}
    revoked = tmp_path / "revoked"
    call_command(*args, "--output", str(revoked), "--revoke-key", key)
    settings.ATTEST_RELEASE_DIR = revoked
    with pytest.raises(ValueError):
        release.current()
    settings.ATTEST_RELEASE_SHA256 = release.sha256(revoked / "release.json")
    assert client.post(url, query).context["status"] == "failed"
    with pytest.raises(ValueError):
        keys.signer()
    (tmp_path / "crl.pem").write_bytes(_crl(signed_release["issuer"], signer.serial_number))
    with pytest.raises(CommandError):
        call_command(*args, "--output", str(tmp_path / "invalid"))


@pytest.mark.parametrize("reason", ["expired", "future", "wrong-issuer", "wrong-purpose"])
def test_untrusted_release(signed_release: dict[str, Any], tmp_path: Path, reason: str) -> None:
    from django.core.management import call_command
    from django.core.management.base import CommandError

    issuer = signed_release["issuer"]
    if reason == "wrong-purpose":
        other = _certificate(
            signed_release["private"], issuer, x509.ExtendedKeyUsageOID.SERVER_AUTH
        )
        (tmp_path / "signer.crt").write_bytes(other.public_bytes(serialization.Encoding.PEM))
    else:
        if reason == "wrong-issuer":
            issuer = ec.generate_private_key(ec.SECP256R1())
        offset = {"expired": -91, "future": 1}.get(reason, 0)
        (tmp_path / "crl.pem").write_bytes(_crl(issuer, offset=offset))
    with pytest.raises(CommandError):
        call_command(*signed_release["args"], "--output", str(tmp_path / "invalid"))
    assert not (tmp_path / "invalid").exists()
