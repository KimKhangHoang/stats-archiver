"""Shared fixtures for tests that need a real Postgres.

Start the local database with `docker compose up -d` before running them.
Each test gets its own empty schema, so tests cannot affect each other and
nothing is left behind in the database.
"""

import os
import uuid
from collections.abc import Iterator

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from stats_archiver import retry
from stats_archiver.migrate import apply_migrations

# Matches the database defined in compose.yaml. It uses 127.0.0.1 and not localhost,
# because localhost can resolve to an IPv6 address that Docker does not answer on.
LOCAL_DATABASE_URL = "postgresql://stats_archiver:stats_archiver@127.0.0.1:5432/stats_archiver"


@pytest.fixture(autouse=True)
def retry_pauses(monkeypatch) -> list[float]:
    """Records the pauses between retries instead of waiting, so no test sleeps."""
    pauses: list[float] = []
    monkeypatch.setattr(retry, "sleep", pauses.append)
    return pauses


@pytest.fixture(scope="session")
def database_url() -> str:
    """Where the test database is. Skips the test if it cannot be reached."""
    # The timeout applies to every connection the tests open, so none can wait forever.
    url = make_conninfo(os.environ.get("TEST_DATABASE_URL", LOCAL_DATABASE_URL), connect_timeout=5)
    try:
        psycopg.connect(url).close()
    except psycopg.OperationalError as exc:
        # In CI a missing database is a broken build, not a reason to skip.
        if os.environ.get("CI"):
            raise
        pytest.skip(f"Postgres is not reachable. Start it with `docker compose up -d`. ({exc})")
    return url


@pytest.fixture
def schema_url(database_url: str) -> Iterator[str]:
    """A connection string that points at a new empty schema, removed after the test."""
    schema = f"test_{uuid.uuid4().hex}"
    with psycopg.connect(database_url, autocommit=True) as admin:
        admin.execute(sql.SQL("create schema {}").format(sql.Identifier(schema)))
        try:
            yield make_conninfo(database_url, options=f"-c search_path={schema}")
        finally:
            admin.execute(sql.SQL("drop schema {} cascade").format(sql.Identifier(schema)))


@pytest.fixture
def conn(schema_url: str) -> Iterator[psycopg.Connection]:
    """A connection to an empty schema."""
    with psycopg.connect(schema_url, autocommit=True) as connection:
        yield connection


@pytest.fixture
def db(conn: psycopg.Connection) -> psycopg.Connection:
    """A connection to a schema with all migrations applied."""
    apply_migrations(conn)
    return conn
