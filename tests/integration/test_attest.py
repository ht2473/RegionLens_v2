"""Проверка выдачи без передачи исходного файла и личных сведений на страницу проверки."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import pytest
from cryptography.hazmat.primitives import serialization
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
