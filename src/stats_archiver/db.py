"""Database connections."""

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo

# Without a limit, a database that never answers would leave the job waiting forever.
DEFAULT_CONNECT_TIMEOUT_SECONDS = 10


def with_connect_timeout(database_url: str) -> str:
    """Add the default connection timeout unless the connection string sets its own."""
    if "connect_timeout" in conninfo_to_dict(database_url):
        return database_url
    return make_conninfo(database_url, connect_timeout=DEFAULT_CONNECT_TIMEOUT_SECONDS)


def connect(database_url: str) -> psycopg.Connection:
    """Open a connection to Postgres.

    Statements are committed as they run. Code that needs several statements to
    succeed or fail together wraps them in `with conn.transaction():`.
    """
    return psycopg.connect(with_connect_timeout(database_url), autocommit=True)
