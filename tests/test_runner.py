import uuid

from stats_archiver.batch import PartialFailure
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


def test_rows_saved_before_a_partial_failure_are_counted(db):
    def collect(conn):
        raise PartialFailure(12, {"weatherwave": RuntimeError("timed out")})

    assert run_source(db, RUN_ID, "goatcounter", collect) is False

    assert db.execute(QUERY).fetchall() == [
        (RUN_ID, "goatcounter", "failed", 12, "1 failed: weatherwave: timed out", True)
    ]
