import psycopg
import pytest

from stats_archiver.migrate import apply_migrations, load_migrations

EXPECTED_TABLES = {
    "github_traffic_daily",
    "github_referrers_snapshot",
    "github_paths_snapshot",
    "goatcounter_daily",
    "runs",
    "schema_migrations",
}


def table_names(conn: psycopg.Connection) -> set[str]:
    rows = conn.execute(
        "select table_name from information_schema.tables where table_schema = current_schema()"
    )
    return {row[0] for row in rows}


def test_bundled_migrations_are_found_in_order():
    versions = [migration.version for migration in load_migrations()]

    assert versions[0] == "0001_initial_schema"
    assert versions == sorted(versions)


def test_migrations_create_every_table(conn):
    applied = apply_migrations(conn)

    assert applied == [migration.version for migration in load_migrations()]
    assert table_names(conn) == EXPECTED_TABLES


def test_running_twice_applies_nothing_the_second_time(conn):
    apply_migrations(conn)

    assert apply_migrations(conn) == []
    assert table_names(conn) == EXPECTED_TABLES


def test_only_new_migrations_are_applied(conn, tmp_path):
    (tmp_path / "0001_first.sql").write_text("create table first (id integer);")
    assert apply_migrations(conn, tmp_path) == ["0001_first"]

    (tmp_path / "0002_second.sql").write_text("create table second (id integer);")
    assert apply_migrations(conn, tmp_path) == ["0002_second"]

    recorded = [row[0] for row in conn.execute("select version from schema_migrations order by 1")]
    assert recorded == ["0001_first", "0002_second"]


def test_a_failing_migration_leaves_nothing_behind(conn, tmp_path):
    (tmp_path / "0001_good.sql").write_text("create table good (id integer);")
    # The first statement works and the second fails, so the whole file must be undone.
    (tmp_path / "0002_bad.sql").write_text(
        "create table half_done (id integer); select * from no_such_table;"
    )

    with pytest.raises(psycopg.errors.UndefinedTable):
        apply_migrations(conn, tmp_path)

    assert table_names(conn) == {"good", "schema_migrations"}
    recorded = [row[0] for row in conn.execute("select version from schema_migrations")]
    assert recorded == ["0001_good"]

    # Once the file is fixed, the next run picks up where it stopped.
    (tmp_path / "0002_bad.sql").write_text("create table half_done (id integer);")
    assert apply_migrations(conn, tmp_path) == ["0002_bad"]
