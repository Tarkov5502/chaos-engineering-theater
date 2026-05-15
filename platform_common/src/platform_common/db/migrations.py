"""Tiny forward-only SQL migration runner.

We deliberately don't pull in Alembic. The platform's services have very
small schemas, and Alembic's introspection layer adds operational weight
that isn't paying for itself here.

Convention:
  * Each migration lives in `<service>/migrations/NNNN_name.sql`.
  * NNNN is a zero-padded version that strictly increases.
  * Each file is run inside a single transaction; if it fails halfway,
    the transaction rolls back and the version table isn't updated.
  * A `platform_schema_versions` table records which migrations have been
    applied. Re-running is a no-op.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

_FILENAME_RE = re.compile(r"^(\d{4})_(.+)\.sql$")

SCHEMA_TABLE = "platform_schema_versions"

_BOOTSTRAP_SQL = f"""
CREATE TABLE IF NOT EXISTS {SCHEMA_TABLE} (
    service     TEXT NOT NULL,
    version     INTEGER NOT NULL,
    name        TEXT NOT NULL,
    applied_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    sha256      TEXT NOT NULL,
    PRIMARY KEY (service, version)
);
"""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str
    sha256: str


def discover(directory: str | Path) -> list[Migration]:
    """Return all NNNN_name.sql migrations under `directory`, sorted by version."""
    import hashlib

    path = Path(directory)
    if not path.is_dir():
        return []
    out: list[Migration] = []
    for entry in sorted(path.iterdir()):
        m = _FILENAME_RE.match(entry.name)
        if not m or not entry.is_file():
            continue
        sql = entry.read_text(encoding="utf-8")
        out.append(
            Migration(
                version=int(m.group(1)),
                name=m.group(2),
                sql=sql,
                sha256=hashlib.sha256(sql.encode()).hexdigest(),
            )
        )
    return out


async def apply(pool, *, service: str, directory: str | Path) -> list[int]:
    """Apply any not-yet-applied migrations. Returns the versions newly applied.

    Each migration runs in its own transaction. We refuse to apply a
    migration whose recorded sha256 differs from the file on disk — that
    would indicate the file was edited after deployment, which is a
    forward-only-migration violation.
    """
    migrations = discover(directory)
    if not migrations:
        return []

    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute(_BOOTSTRAP_SQL)

    async with pool.acquire() as conn:
        applied = {
            int(row["version"]): str(row["sha256"])
            for row in await conn.fetch(
                f"SELECT version, sha256 FROM {SCHEMA_TABLE} WHERE service = $1",
                service,
            )
        }

    newly_applied: list[int] = []
    for migration in migrations:
        if migration.version in applied:
            if applied[migration.version] != migration.sha256:
                raise RuntimeError(
                    f"migration {service}/{migration.version:04d}_{migration.name} "
                    f"sha256 drifted: file={migration.sha256}, db={applied[migration.version]}"
                )
            continue
        async with pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(migration.sql)
                await conn.execute(
                    f"INSERT INTO {SCHEMA_TABLE} (service, version, name, sha256) "
                    f"VALUES ($1, $2, $3, $4)",
                    service,
                    migration.version,
                    migration.name,
                    migration.sha256,
                )
        newly_applied.append(migration.version)
        logger.info("migration applied", extra={"service": service, "version": migration.version, "name": migration.name})
    return newly_applied
