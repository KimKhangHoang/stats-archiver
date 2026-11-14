"""Save rows to Postgres.

Every function here is an upsert: a row is inserted, or updated if one with the
same key already exists. The newest day from each source is usually a partial
count, so later runs overwrite it with the final number. It also means that
running the job twice leaves the same data as running it once.

Each call saves all of its rows or none of them.
"""

from collections.abc import Iterable

import psycopg

from stats_archiver.models import GoatCounterDay, PathSnapshot, ReferrerSnapshot, TrafficDay

UPSERT_TRAFFIC = """
    insert into github_traffic_daily (repo, day, kind, count, uniques)
    values (%s, %s, %s, %s, %s)
    on conflict (repo, day, kind) do update
    set count = excluded.count,
        uniques = excluded.uniques,
        fetched_at = now()
"""

UPSERT_REFERRERS = """
    insert into github_referrers_snapshot (repo, captured_on, referrer, count, uniques)
    values (%s, %s, %s, %s, %s)
    on conflict (repo, captured_on, referrer) do update
    set count = excluded.count,
        uniques = excluded.uniques,
        fetched_at = now()
"""

UPSERT_PATHS = """
    insert into github_paths_snapshot (repo, captured_on, path, title, count, uniques)
    values (%s, %s, %s, %s, %s, %s)
    on conflict (repo, captured_on, path) do update
    set title = excluded.title,
        count = excluded.count,
        uniques = excluded.uniques,
        fetched_at = now()
"""

UPSERT_GOATCOUNTER = """
    insert into goatcounter_daily (site, path, is_event, day, count)
    values (%s, %s, %s, %s, %s)
    on conflict (site, path, is_event, day) do update
    set count = excluded.count,
        fetched_at = now()
"""


def _upsert(conn: psycopg.Connection, query: str, params: list[tuple]) -> int:
    """Run one upsert statement for every row and return how many rows were sent."""
    if not params:
        return 0
    with conn.transaction(), conn.cursor() as cursor:
        cursor.executemany(query, params)
    return len(params)


def upsert_traffic(conn: psycopg.Connection, rows: Iterable[TrafficDay]) -> int:
    """Save daily views and clones."""
    params = [(row.repo, row.day, row.kind, row.count, row.uniques) for row in rows]
    return _upsert(conn, UPSERT_TRAFFIC, params)


def upsert_referrers(conn: psycopg.Connection, rows: Iterable[ReferrerSnapshot]) -> int:
    """Save referrer totals for the day they were captured."""
    params = [(row.repo, row.captured_on, row.referrer, row.count, row.uniques) for row in rows]
    return _upsert(conn, UPSERT_REFERRERS, params)


def upsert_paths(conn: psycopg.Connection, rows: Iterable[PathSnapshot]) -> int:
    """Save popular path totals for the day they were captured."""
    params = [
        (row.repo, row.captured_on, row.path, row.title, row.count, row.uniques) for row in rows
    ]
    return _upsert(conn, UPSERT_PATHS, params)


def upsert_goatcounter(conn: psycopg.Connection, rows: Iterable[GoatCounterDay]) -> int:
    """Save daily visitors per page or event."""
    params = [(row.site, row.path, row.is_event, row.day, row.count) for row in rows]
    return _upsert(conn, UPSERT_GOATCOUNTER, params)
