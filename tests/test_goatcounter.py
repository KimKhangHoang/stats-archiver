"""GoatCounter tests. They use saved sample responses and make no live calls."""

import json
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
import respx

from stats_archiver import goatcounter
from stats_archiver.batch import PartialFailure
from stats_archiver.goatcounter import (
    PAGE_SIZE,
    GoatCounterClient,
    GoatCounterError,
    archive_goatcounter,
    parse_hits,
    request_window,
)
from stats_archiver.models import GoatCounterDay
from stats_archiver.retry import MAX_ATTEMPTS

FIXTURES = Path(__file__).parent / "fixtures" / "goatcounter"
SITE = "mysite"
OTHER_SITE = "othersite"
START = datetime(2026, 10, 30, tzinfo=UTC)
END = datetime(2026, 11, 13, 11, tzinfo=UTC)
NOW = datetime(2026, 11, 13, 11, 25, tzinfo=UTC)


def sample(name: str):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def hits_url(site: str = SITE) -> str:
    return f"https://{site}.goatcounter.com/api/v0/stats/hits"


def hit(path_id: int, path: str, days: dict[str, int], *, event: bool = False) -> dict:
    """A path entry shaped like GoatCounter's, with only the fields the archiver reads."""
    stats = [{"day": day, "daily": count} for day, count in days.items()]
    return {"path_id": path_id, "path": path, "event": event, "stats": stats}


@pytest.fixture
def goatcounter_api():
    """Stands in for GoatCounter. Any call that is not mocked fails the test."""
    with respx.mock() as router:
        yield router


@pytest.fixture
def client():
    """A client for two sites that does not pause between requests."""
    tokens = {SITE: "token-1", OTHER_SITE: "token-2"}
    with GoatCounterClient(tokens, min_interval=0) as goatcounter_client:
        yield goatcounter_client


def test_each_day_with_visitors_becomes_a_row():
    rows = parse_hits(SITE, sample("stats_hits")["hits"])

    assert rows == [
        GoatCounterDay(SITE, "/weather-wave", False, date(2026, 11, 1), 1),
        GoatCounterDay(SITE, "/weather-wave", False, date(2026, 11, 2), 3),
        GoatCounterDay(SITE, "/weather-wave", False, date(2026, 11, 3), 1),
        GoatCounterDay(SITE, "/weather-wave", False, date(2026, 11, 11), 1),
        GoatCounterDay(SITE, "use-my-location", True, date(2026, 11, 3), 1),
        GoatCounterDay(SITE, "search", True, date(2026, 11, 2), 1),
    ]


def test_saved_counts_add_up_to_the_reported_total():
    payload = sample("stats_hits")

    # The first day of this sample had no visitors, so leaving it out loses nothing.
    assert sum(row.count for row in parse_hits(SITE, payload["hits"])) == payload["total"]


def test_the_first_day_is_left_out_because_it_is_only_partly_covered():
    hits = [hit(1, "/", {"2026-11-01": 2, "2026-11-02": 5, "2026-11-03": 1})]

    assert parse_hits(SITE, hits) == [
        GoatCounterDay(SITE, "/", False, date(2026, 11, 2), 5),
        GoatCounterDay(SITE, "/", False, date(2026, 11, 3), 1),
    ]


def test_a_quiet_first_day_does_not_shift_which_day_is_left_out():
    hits = [hit(1, "/", {"2026-11-01": 0, "2026-11-02": 4})]

    assert parse_hits(SITE, hits) == [GoatCounterDay(SITE, "/", False, date(2026, 11, 2), 4)]


def test_no_paths_gives_no_rows():
    assert parse_hits(SITE, []) == []


@pytest.mark.parametrize(
    "now",
    [
        datetime(2026, 11, 17, 2, 37, 15, tzinfo=UTC),
        # The same moment in UTC+11 gives the same window.
        datetime(2026, 11, 17, 13, 37, 15, tzinfo=timezone(timedelta(hours=11))),
    ],
)
def test_the_window_ends_on_the_hour_and_starts_at_midnight_utc(now):
    start, end = request_window(now)

    assert end == datetime(2026, 11, 17, 2, tzinfo=UTC)
    # 14 complete days, today so far, and one extra day that parsing leaves out.
    assert start == datetime(2026, 11, 2, tzinfo=UTC)


def test_the_client_sends_each_sites_own_token_and_the_range(goatcounter_api, client):
    first = goatcounter_api.get(hits_url(SITE)).respond(json={"hits": [], "more": False})
    second = goatcounter_api.get(hits_url(OTHER_SITE)).respond(json={"hits": [], "more": False})

    assert client.hits(SITE, START, END) == []
    assert client.hits(OTHER_SITE, START, END) == []

    request = first.calls.last.request
    assert request.headers["Authorization"] == "Bearer token-1"
    assert dict(request.url.params) == {
        "start": "2026-10-30T00:00:00Z",
        "end": "2026-11-13T11:00:00Z",
        "limit": str(PAGE_SIZE),
    }
    assert second.calls.last.request.headers["Authorization"] == "Bearer token-2"


def test_paging_continues_until_there_are_no_more_paths(goatcounter_api, client):
    first_page = [hit(1, "/", {"2026-11-01": 9}), hit(2, "/about", {"2026-11-01": 5})]
    second_page = [hit(3, "/contact", {"2026-11-01": 1})]
    route = goatcounter_api.get(hits_url()).mock(
        side_effect=[
            httpx.Response(200, json={"hits": first_page, "more": True}),
            httpx.Response(200, json={"hits": second_page, "more": False}),
        ]
    )

    assert client.hits(SITE, START, END) == first_page + second_page

    assert "exclude_paths" not in route.calls[0].request.url.params
    # GoatCounter only accepts the IDs as one comma-separated value.
    assert route.calls[1].request.url.params["exclude_paths"] == "1,2"


def test_paging_stops_with_an_error_when_no_new_paths_arrive(goatcounter_api, client):
    # A server that ignores the exclusions keeps sending the same page.
    same_page = {"hits": [hit(1, "/", {"2026-11-01": 9})], "more": True}
    goatcounter_api.get(hits_url()).respond(json=same_page)

    with pytest.raises(GoatCounterError, match="none of them were new"):
        client.hits(SITE, START, END)


def test_a_refused_request_raises_with_goatcounters_message(goatcounter_api):
    route = goatcounter_api.get(hits_url()).respond(401, json=sample("error_unknown_token"))

    with (
        GoatCounterClient({SITE: "secret-value"}, min_interval=0) as client,
        pytest.raises(GoatCounterError) as error,
    ):
        client.hits(SITE, START, END)

    assert error.value.status_code == 401
    assert str(error.value) == f"GoatCounter returned 401 for {SITE}: unknown token"
    # The error ends up in logs, so it must never include the token itself.
    assert "secret-value" not in str(error.value)
    # Only a 404 is tried again.
    assert route.call_count == 1


def test_a_not_found_answer_is_tried_again(goatcounter_api, client):
    # This is how GoatCounter has answered the first request of the day for a token.
    route = goatcounter_api.get(hits_url()).mock(
        side_effect=[
            httpx.Response(404, json={"error": "not found"}),
            httpx.Response(200, json={"hits": [], "more": False}),
        ]
    )

    assert client.hits(SITE, START, END) == []
    assert route.call_count == 2


def test_a_not_found_answer_that_persists_raises(goatcounter_api, client):
    route = goatcounter_api.get(hits_url()).respond(404, json={"error": "not found"})

    with pytest.raises(GoatCounterError, match="404 for mysite: not found"):
        client.hits(SITE, START, END)
    assert route.call_count == MAX_ATTEMPTS


def test_a_failing_site_does_not_stop_the_others(db, goatcounter_api, client):
    goatcounter_api.get(hits_url(SITE)).respond(401, json=sample("error_unknown_token"))
    goatcounter_api.get(hits_url(OTHER_SITE)).respond(json=sample("stats_hits"))

    with pytest.raises(PartialFailure) as failure:
        archive_goatcounter(db, client, [SITE, OTHER_SITE], NOW)

    assert failure.value.rows_written == 6
    assert (
        str(failure.value)
        == f"1 failed: {SITE}: GoatCounter returned 401 for {SITE}: unknown token"
    )
    sites = db.execute("select distinct site from goatcounter_daily").fetchall()
    assert sites == [(OTHER_SITE,)]


def test_a_failure_without_json_still_raises(goatcounter_api, client):
    goatcounter_api.get(hits_url()).respond(502, text="Bad Gateway")

    with pytest.raises(GoatCounterError, match="502.*Bad Gateway"):
        client.hits(SITE, START, END)


def test_requests_are_spaced_out_to_stay_under_the_rate_limit(goatcounter_api, monkeypatch):
    goatcounter_api.get(hits_url()).respond(json={"hits": [], "more": False})
    pauses: list[float] = []
    monkeypatch.setattr(goatcounter, "sleep", pauses.append)

    # The interval is long so the test cannot pass by accident, and sleep is replaced.
    with GoatCounterClient({SITE: "token"}, min_interval=10) as client:
        client.hits(SITE, START, END)
        client.hits(SITE, START, END)

    # The first request goes straight away. The second waits out the rest of the interval.
    assert len(pauses) == 1
    assert 0 < pauses[0] <= 10


def test_archiving_saves_rows_for_every_site(db, goatcounter_api, client):
    route = goatcounter_api.get(hits_url(SITE)).respond(json=sample("stats_hits"))
    goatcounter_api.get(hits_url(OTHER_SITE)).respond(json=sample("stats_hits"))

    saved = archive_goatcounter(db, client, [SITE, OTHER_SITE], NOW)

    assert saved == 12
    per_site = "select site, count(*), sum(count) from goatcounter_daily group by site order by 1"
    assert db.execute(per_site).fetchall() == [(SITE, 6, 8), (OTHER_SITE, 6, 8)]

    events = "select path, day, count from goatcounter_daily where site = %s and is_event"
    assert db.execute(events + " order by path", (SITE,)).fetchall() == [
        ("search", date(2026, 11, 2), 1),
        ("use-my-location", date(2026, 11, 3), 1),
    ]

    params = route.calls.last.request.url.params
    assert (params["start"], params["end"]) == ("2026-10-29T00:00:00Z", "2026-11-13T11:00:00Z")


def test_archiving_twice_leaves_the_same_rows(db, goatcounter_api, client):
    goatcounter_api.get(hits_url()).respond(json=sample("stats_hits"))
    query = "select site, path, is_event, day, count from goatcounter_daily order by path, day"

    archive_goatcounter(db, client, [SITE], NOW)
    after_first_run = db.execute(query).fetchall()
    archive_goatcounter(db, client, [SITE], NOW)

    assert db.execute(query).fetchall() == after_first_run
    assert len(after_first_run) == 6
