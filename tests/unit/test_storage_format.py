"""Совместимость файлов склада и личных таблиц с предыдущим выпуском."""

from pathlib import Path

import duckdb
import pytest

from apps.warehouse.duckdb_client import open_build_file


@pytest.mark.unit
def test_build_uses_compatible_storage(tmp_path: Path) -> None:
    path = tmp_path / "table.duckdb"
    with open_build_file(path) as db:
        setting = db.execute("SELECT current_setting('storage_compatibility_version')").fetchone()
        assert setting == ("v1.4.0",)
        db.execute("CREATE TABLE sample AS SELECT 2025 AS year, 89_972 AS amount")
    with duckdb.connect(str(path), read_only=True) as db:
        assert db.execute("SELECT * FROM sample").fetchone() == (2025, 89972)
