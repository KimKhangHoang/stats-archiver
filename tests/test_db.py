from psycopg.conninfo import conninfo_to_dict

from stats_archiver.db import DEFAULT_CONNECT_TIMEOUT_SECONDS, connect, with_connect_timeout


def test_a_connect_timeout_is_added_when_none_is_set():
    settings = conninfo_to_dict(with_connect_timeout("postgresql://user:secret@db.example/stats"))

    assert settings["connect_timeout"] == str(DEFAULT_CONNECT_TIMEOUT_SECONDS)
    assert settings["host"] == "db.example"
    assert settings["dbname"] == "stats"


def test_a_connect_timeout_in_the_url_is_kept():
    url = "postgresql://user:secret@db.example/stats?connect_timeout=3"

    assert conninfo_to_dict(with_connect_timeout(url))["connect_timeout"] == "3"


def test_connect_commits_each_statement(database_url):
    with connect(database_url) as conn:
        assert conn.autocommit is True
        assert conn.execute("select 1").fetchone() == (1,)
