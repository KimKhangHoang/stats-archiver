import uuid

from stats_archiver.batch import ItemsFailed
from stats_archiver.runner import run_source

RUN_ID = uuid.uuid4()
QUERY = "select run_id, source, status, rows_written, error, finished_at is not null from runs"


def test_a_source_that_works_is_recorded_as_succeeded(db):
    assert run_source(db, RUN_ID, "github", lambda conn: 34) is True

    assert db.execute(QUERY).fetchall() == [(RUN_ID, "github", "succeeded", 34, None, True)]


def test_a_source_that_fails_is_recorded_without_raising(db):
    def collect(conn):
        raise RuntimeError("GitHub returned 401")

    assert run_source(db, RUN_ID, "github", collect) is False

    assert db.execute(QUERY).fetchall() == [
        (RUN_ID, "github", "failed", 0, "GitHub returned 401", True)
    ]


def test_a_source_where_only_some_items_failed_is_recorded_as_partial(db):
    def collect(conn):
        raise ItemsFailed(12, {"weatherwave": RuntimeError("timed out")}, attempted=3)

    # Partial still counts as not working, so the run's exit code flags it.
    assert run_source(db, RUN_ID, "goatcounter", collect) is False

    assert db.execute(QUERY).fetchall() == [
        (RUN_ID, "goatcounter", "partial", 12, "1 of 3 failed: weatherwave: timed out", True)
    ]


def test_a_source_where_every_item_failed_is_recorded_as_failed(db):
    def collect(conn):
        raise ItemsFailed(0, {"weatherwave": RuntimeError("timed out")}, attempted=1)

    assert run_source(db, RUN_ID, "goatcounter", collect) is False

    [(_, _, status, rows_written, _, _)] = db.execute(QUERY).fetchall()
    assert (status, rows_written) == ("failed", 0)
