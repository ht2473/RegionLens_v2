"""Закрытый ключ службы и доверенные открытые ключи разных выпусков."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from django.conf import settings


def fingerprint(key: Ed25519PublicKey) -> str:
    return hashlib.sha256(key.public_bytes_raw()).hexdigest()


def trusted(identifier: str) -> Ed25519PublicKey:
    if not re.fullmatch("[0-9a-f]{64}", identifier):
        raise ValueError("Некорректный отпечаток ключа")
    from . import release

    approved = release.current()
    if approved:
        approved.accept(identifier)
    directory = Path(settings.ATTEST_DIR)
    path = next((p for p in directory.glob("*.pub") if p.stem == identifier), None)
    if path is None or path.is_symlink() or not path.is_file():
        raise ValueError("Открытый ключ не найден")
    key = serialization.load_pem_public_key(path.read_bytes())
    if not isinstance(key, Ed25519PublicKey) or fingerprint(key) != identifier:
        raise ValueError("Открытый ключ не соответствует отпечатку")
    return key


def signer() -> Ed25519PrivateKey:
    path = Path(settings.ATTEST_DIR) / "signer.pem"
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("Требуется ключ Ed25519")
    trusted(fingerprint(key.public_key()))
    return key


def configured() -> bool:
    try:
        return (Path(settings.ATTEST_DIR) / "signer.pem").is_file()
    except OSError:
        return False
