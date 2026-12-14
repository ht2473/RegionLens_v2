"""Подписанная опись выпуска. Закрытых ключей выпуска на сайте нет."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from django.conf import settings

from apps.attest import cms
from apps.sources import archive

SCHEMA = "regionlens.sources.v1"
FILES = ("release.json", "release.p7s", "root.crt", "revoked.crl")


@dataclass(frozen=True)
class Release:
    digest: str
    data: dict[str, Any]
    valid_until: datetime
    files: dict[str, bytes]

    def accept(self, identifier: str) -> None:
        if identifier in self.data["revoked"] or identifier not in self.data["keys"]:
            raise ValueError("Ключ выдачи отозван или не входит в выпуск")


def enabled() -> bool:
    return bool(
        settings.ATTEST_RELEASE_DIR or settings.ATTEST_ROOT_SHA256 or settings.ATTEST_RELEASE_SHA256
    )


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _tree_root(leaves: list[bytes]) -> str:
    """Корень непустого дерева SHA-256 по RFC 6962, без дублирования последнего листа."""
    while len(leaves) > 1:
        nodes = [
            hashlib.sha256(b"\x01" + left + right).digest()
            for left, right in zip(leaves[::2], leaves[1::2], strict=False)
        ]
        if len(leaves) % 2:
            nodes.append(leaves[-1])
        leaves = nodes
    return leaves[0].hex()


def sources(source: Path) -> dict[str, Any]:
    """Отдельный лист дерева на каждую запись CSV, в порядке получения."""
    manifest = archive.archive_root() / archive.MANIFEST_NAME
    digest = sha256(manifest)
    records = archive.entries()
    if not records or archive.verify() or digest != sha256(manifest):
        raise ValueError("Содержимое архива не сходится с описью")
    leaves = [
        hashlib.sha256(
            b"\x00"
            + json.dumps(
                [getattr(row, field) for field in archive.MANIFEST_FIELDS],
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode()
        ).digest()
        for row in records
    ]
    return {
        "count": len(records),
        "manifest_sha256": digest,
        "merkle_sha256": _tree_root(leaves),
        "parquet_sha256": sha256(source),
    }


def read(directory: Path, root_id: str, expected: str) -> Release:
    """Корень и номер разрешённого выпуска задаются вне каталога с подписью."""
    files = {name: (directory / name).read_bytes() for name in FILES}
    payload = files["release.json"]
    if hashlib.sha256(payload).hexdigest() != expected:
        raise ValueError("Подключён другой выпуск")
    data = json.loads(payload)
    if (
        data["schema"] != SCHEMA
        or data["crl_sha256"] != hashlib.sha256(files["revoked.crl"]).hexdigest()
        or not all(isinstance(data[k], list) for k in ("keys", "revoked"))
        or not all(re.fullmatch("[0-9a-f]{64}", k) for k in data["keys"] + data["revoked"])
    ):
        raise ValueError("Неверный формат выпуска или список отзыва")
    return Release(expected, data, cms.verify(files, root_id), files)


def current() -> Release | None:
    if not enabled():
        return None
    if not all(
        (settings.ATTEST_RELEASE_DIR, settings.ATTEST_ROOT_SHA256, settings.ATTEST_RELEASE_SHA256)
    ):
        raise ValueError("Настройки проверки выпуска неполны")
    try:
        return read(
            Path(settings.ATTEST_RELEASE_DIR),
            settings.ATTEST_ROOT_SHA256,
            settings.ATTEST_RELEASE_SHA256,
        )
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise ValueError("Проверка выпуска не пройдена") from error


def check(source: Path | None = None) -> Release | None:
    release = current()
    if release and sources(source or Path(settings.SOURCE_PARQUET_PATH)) != release.data["sources"]:
        raise ValueError("Источники не соответствуют подписанному выпуску")
    return release


@lru_cache(maxsize=2)
def _warehouse_digest(path: Path, _stat: tuple[int, ...]) -> str:
    return sha256(path)


def warehouse_digest() -> str:
    path = Path(settings.DUCKDB_PATH)
    stat = path.stat()
    return _warehouse_digest(path, (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
