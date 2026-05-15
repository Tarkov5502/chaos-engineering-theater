"""Migration runner tests.

Exercises against a real Postgres if `INTEGRATION_PG_DSN` is set, otherwise
the test is skipped. The unit-level invariants (discover order, sha drift
detection) we test against the file-system without a DB.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from platform_common.db.migrations import Migration, apply, discover


def test_discover_picks_up_versions_in_order(tmp_path: Path) -> None:
    (tmp_path / "0003_third.sql").write_text("SELECT 3;")
    (tmp_path / "0001_first.sql").write_text("SELECT 1;")
    (tmp_path / "0002_second.sql").write_text("SELECT 2;")
    (tmp_path / "README.txt").write_text("not a migration")
    out = discover(tmp_path)
    assert [m.version for m in out] == [1, 2, 3]
    assert [m.name for m in out] == ["first", "second", "third"]


def test_discover_empty_dir_returns_empty(tmp_path: Path) -> None:
    assert discover(tmp_path) == []
    assert discover(tmp_path / "missing") == []


def test_migration_sha_distinguishes_content(tmp_path: Path) -> None:
    (tmp_path / "0001_a.sql").write_text("SELECT 1;")
    m1 = discover(tmp_path)[0]
    (tmp_path / "0001_a.sql").write_text("SELECT 2;")
    m2 = discover(tmp_path)[0]
    assert m1.sha256 != m2.sha256


@pytest.mark.integration
async def test_apply_against_real_pg(tmp_path: Path) -> None:
    dsn = os.environ.get("INTEGRATION_PG_DSN")
    if not dsn:
        pytest.skip("INTEGRATION_PG_DSN not set")
    import asyncpg

    (tmp_path / "0001_tbl.sql").write_text(
        "CREATE TABLE IF NOT EXISTS migration_test_t (id INT PRIMARY KEY);"
    )
    pool = await asyncpg.create_pool(dsn=dsn, min_size=1, max_size=2)
    try:
        first = await apply(pool, service="test-svc", directory=tmp_path)
        again = await apply(pool, service="test-svc", directory=tmp_path)
        assert first == [1]
        assert again == []  # idempotent
    finally:
        await pool.close()
