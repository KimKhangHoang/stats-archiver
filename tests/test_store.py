import uuid
from datetime import date

import psycopg
import pytest

from stats_archiver.models import GoatCounterDay, PathSnapshot, ReferrerSnapshot, TrafficDay
from stats_archiver.store import (
    finish_run,
    start_run,
    upsert_goatcounter,
    upsert_paths,
    upsert_referrers,
    upsert_traffic,
)

REPO = "octocat/hello-world"


def fetch_all(conn: psycopg.Connection, query: str) -> list[tuple]:
    return conn.execute(query).fetchall()


def test_traffic_rows_are_inserted(db):
    rows = [
        TrafficDay(REPO, date(2026, 11, 1), "views", 25, 4),
        TrafficDay(REPO, date(2026, 11, 1), "clones", 44, 21),
        TrafficDay(REPO, date(2026, 11, 2), "views", 0, 0),
    ]

    assert upsert_traffic(db, rows) == 3

    saved = fetch_all(
        db, "select repo, day, kind, count, uniques from github_traffic_daily order by day, kind"
    )
    assert saved == [
        (REPO, date(2026, 11, 1), "clones", 44, 21),
        (REPO, date(2026, 11, 1), "views", 25, 4),
        (REPO, date(2026, 11, 2), "views", 0, 0),
    ]


def test_a_later_run_overwrites_a_partial_day(db):
    upsert_traffic(db, [TrafficDay(REPO, date(2026, 11, 12), "views", 3, 2)])
    upsert_traffic(db, [TrafficDay(REPO, date(2026, 11, 12), "views", 9, 5)])

    assert fetch_all(db, "select count, uniques from github_traffic_daily") == [(9, 5)]


def test_saving_the_same_rows_twice_changes_nothing(db):
    rows = [
        TrafficDay(REPO, date(2026, 11, 1), "views", 25, 4),
        TrafficDay(REPO, date(2026, 11, 2), "views", 2, 2),
    ]
    query = "select repo, day, kind, count, uniques from github_traffic_daily order by day"

    upsert_traffic(db, rows)
    after_first_run = fetch_all(db, query)
    upsert_traffic(db, rows)

    assert fetch_all(db, query) == after_first_run
    assert len(after_first_run) == 2


def test_saving_again_updates_fetched_at(db):
    row = TrafficDay(REPO, date(2026, 11, 1), "views", 25, 4)

    upsert_traffic(db, [row])
    first = fetch_all(db, "select fetched_at from github_traffic_daily")[0][0]
    upsert_traffic(db, [row])
    second = fetch_all(db, "select fetched_at from github_traffic_daily")[0][0]

    assert second > first


def test_saving_no_rows_is_allowed(db):
    assert upsert_traffic(db, []) == 0
    assert upsert_referrers(db, []) == 0
    assert upsert_paths(db, []) == 0
    assert upsert_goatcounter(db, []) == 0


def test_a_bad_row_saves_none_of_the_batch(db):
    rows = [
        TrafficDay(REPO, date(2026, 11, 1), "views", 25, 4),
        # The database only accepts "views" and "clones".
        TrafficDay(REPO, date(2026, 11, 2), "stars", 1, 1),  # type: ignore[arg-type]
    ]

    with pytest.raises(psycopg.errors.CheckViolation):
        upsert_traffic(db, rows)

    assert fetch_all(db, "select count(*) from github_traffic_daily") == [(0,)]


def test_referrers_keep_one_snapshot_per_day(db):
    upsert_referrers(db, [ReferrerSnapshot(REPO, date(2026, 11, 12), "github.com", 20, 4)])
    # A second run on the same day replaces that day's snapshot.
    upsert_referrers(db, [ReferrerSnapshot(REPO, date(2026, 11, 12), "github.com", 29, 5)])
    # The next day is stored as its own snapshot.
    upsert_referrers(db, [ReferrerSnapshot(REPO, date(2026, 11, 13), "github.com", 31, 5)])

    saved = fetch_all(
        db, "select captured_on, count, uniques from github_referrers_snapshot order by captured_on"
    )
    assert saved == [(date(2026, 11, 12), 29, 5), (date(2026, 11, 13), 31, 5)]


def test_paths_update_the_title_as_well_as_the_counts(db):
    path = "/octocat/hello-world"
    upsert_paths(db, [PathSnapshot(REPO, date(2026, 11, 12), path, "Old title", 40, 5)])
    upsert_paths(db, [PathSnapshot(REPO, date(2026, 11, 12), path, "Overview", 48, 6)])

    saved = fetch_all(db, "select path, title, count, uniques from github_paths_snapshot")
    assert saved == [(path, "Overview", 48, 6)]


def test_goatcounter_rows_are_upserted(db):
    upsert_goatcounter(db, [GoatCounterDay("weatherwave", "/", False, date(2026, 11, 13), 1)])
    upsert_goatcounter(db, [GoatCounterDay("weatherwave", "/", False, date(2026, 11, 13), 4)])

    saved = fetch_all(db, "select site, path, is_event, day, count from goatcounter_daily")
    assert saved == [("weatherwave", "/", False, date(2026, 11, 13), 4)]


def test_a_page_and_an_event_with_the_same_name_are_kept_apart(db):
    day = date(2026, 11, 13)
    rows = [
        GoatCounterDay("weatherwave", "search", False, day, 3),
        GoatCounterDay("weatherwave", "search", True, day, 1),
    ]

    assert upsert_goatcounter(db, rows) == 2

    saved = fetch_all(db, "select is_event, count from goatcounter_daily order by is_event")
    assert saved == [(False, 3), (True, 1)]


def test_a_started_run_is_saved_straight_away_as_running(db):
    run_id = uuid.uuid4()

    row_id = start_run(db, run_id, "github")

    saved = fetch_all(db, "select id, run_id, source, status, finished_at from runs")
    assert saved == [(row_id, run_id, "github", "running", None)]


def test_finishing_a_run_records_the_outcome(db):
    first = start_run(db, uuid.uuid4(), "github")
    second = start_run(db, uuid.uuid4(), "goatcounter")

    finish_run(db, first, "succeeded", 34)
    finish_run(db, second, "failed", 0, error="GoatCounter returned 401")

    saved = fetch_all(
        db,
        "select source, status, rows_written, error, finished_at is not null from runs order by id",
    )
    assert saved == [
        ("github", "succeeded", 34, None, True),
        ("goatcounter", "failed", 0, "GoatCounter returned 401", True),
    ]
