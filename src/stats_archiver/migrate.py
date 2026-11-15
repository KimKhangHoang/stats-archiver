"""Apply the SQL migration files in order, each one only once.

Migrations are plain .sql files named with a number prefix, such as
0001_initial_schema.sql. A table called schema_migrations records which ones have
run, so calling this again only applies files added since.
"""

from dataclasses import dataclass
from importlib import resources
from importlib.resources.abc import Traversable

import psycopg

MIGRATIONS = resources.files("stats_archiver") / "migrations"

# An arbitrary number that identifies this program's migration lock within Postgres.
LOCK_KEY = 7215001


@dataclass(frozen=True)
class Migration:
    version: str
    sql: str


def load_migrations(source: Traversable = MIGRATIONS) -> list[Migration]:
    """Read the migration files from a folder, sorted by file name."""
    files = sorted(
        (item for item in source.iterdir() if item.name.endswith(".sql")),
        key=lambda item: item.name,
    )
    return [
        Migration(version=item.name.removesuffix(".sql"), sql=item.read_text(encoding="utf-8"))
        for item in files
    ]


def apply_migrations(conn: psycopg.Connection, source: Traversable = MIGRATIONS) -> list[str]:
    """Apply every migration that has not run yet and return the versions applied."""
    # The lock stops two copies of the job from applying the same migration at once.
    conn.execute("select pg_advisory_lock(%s)", (LOCK_KEY,))
    try:
        conn.execute(
            """
            create table if not exists schema_migrations (
                version    text        primary key,
                applied_at timestamptz not null default now()
            )
            """
        )
        already_applied = {row[0] for row in conn.execute("select version from schema_migrations")}

        applied = []
        for migration in load_migrations(source):
            if migration.version in already_applied:
                continue
            # A migration and its record are saved together, so a file that fails
            # part way leaves nothing behind and can be fixed and run again.
            with conn.transaction():
                conn.execute(migration.sql)
                conn.execute(
                    "insert into schema_migrations (version) values (%s)", (migration.version,)
                )
            applied.append(migration.version)
        return applied
    finally:
        conn.execute("select pg_advisory_unlock(%s)", (LOCK_KEY,))
