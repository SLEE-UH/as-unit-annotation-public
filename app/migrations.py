"""Explicit schema migration runner, separate from application runtime access."""

from __future__ import annotations

import os
from pathlib import Path

import psycopg

_MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "database" / "migrations"


class MigrationUnavailable(Exception):
    """Migration configuration or database service is unavailable."""


def migrate_schema() -> list[str]:
    """Apply pending SQL files with the separately configured migration role."""
    migration_url = os.environ.get("DATABASE_MIGRATION_URL")
    if not migration_url:
        raise MigrationUnavailable from None
    applied: list[str] = []
    try:
        with psycopg.connect(migration_url) as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations "
                "(migration_name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
            )
            for migration in sorted(_MIGRATIONS_DIR.glob("*.sql")):
                with connection.transaction():
                    exists = connection.execute(
                        "SELECT 1 FROM schema_migrations WHERE migration_name = %s",
                        (migration.name,),
                    ).fetchone()
                    if exists:
                        continue
                    for statement in migration.read_text(encoding="utf-8").split(";"):
                        if statement.strip():
                            connection.execute(statement)
                    connection.execute(
                        "INSERT INTO schema_migrations (migration_name) VALUES (%s)",
                        (migration.name,),
                    )
                applied.append(migration.name)
    except (psycopg.Error, OSError, ValueError):
        raise MigrationUnavailable from None
    return applied


if __name__ == "__main__":
    migrate_schema()
