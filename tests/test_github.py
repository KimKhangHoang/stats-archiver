"""GitHub traffic tests. They use saved sample responses and make no live calls."""

import json
from datetime import date
from pathlib import Path

import httpx
import pytest
import respx

from stats_archiver.batch import PartialFailure
from stats_archiver.github import (
    API_URL,
    API_VERSION,
    GitHubClient,
    GitHubError,
    archive_github,
    parse_paths,
    parse_referrers,
    parse_traffic,
)
from stats_archiver.models import PathSnapshot, ReferrerSnapshot, TrafficDay

FIXTURES = Path(__file__).parent / "fixtures" / "github"
REPO = "octocat/hello-world"
CAPTURED_ON = date(2026, 11, 13)


def sample(name: str):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture
def github_api():
    """Stands in for the GitHub API. Any call that is not mocked fails the test."""
    with respx.mock(base_url=API_URL) as router:
        yield router


def mock_all_endpoints(router: respx.MockRouter, repo: str = REPO) -> None:
    router.get(f"/repos/{repo}/traffic/views").respond(json=sample("views"))
    router.get(f"/repos/{repo}/traffic/clones").respond(json=sample("clones"))
    router.get(f"/repos/{repo}/traffic/popular/referrers").respond(json=sample("referrers"))
    router.get(f"/repos/{repo}/traffic/popular/paths").respond(json=sample("paths"))


def test_views_become_one_row_per_day():
    rows = parse_traffic(REPO, "views", sample("views"))

    assert len(rows) == 14
    assert rows[0] == TrafficDay(REPO, date(2026, 10, 30), "views", 1, 1)
    assert rows[2] == TrafficDay(REPO, date(2026, 11, 1), "views", 25, 4)
    assert rows[-1].day == date(2026, 11, 12)


def test_days_with_no_traffic_are_kept_as_zero():
    rows = parse_traffic(REPO, "views", sample("views"))

    assert TrafficDay(REPO, date(2026, 11, 8), "views", 0, 0) in rows


def test_daily_counts_add_up_to_the_reported_total():
    payload = sample("views")

    assert sum(row.count for row in parse_traffic(REPO, "views", payload)) == payload["count"]


def test_clones_are_read_from_their_own_key():
    rows = parse_traffic(REPO, "clones", sample("clones"))

    assert len(rows) == 14
    assert rows[0] == TrafficDay(REPO, date(2026, 10, 30), "clones", 19, 7)
    assert {row.kind for row in rows} == {"clones"}


def test_a_repo_with_no_traffic_gives_no_rows():
    assert parse_traffic(REPO, "views", {"count": 0, "uniques": 0, "views": []}) == []
    assert parse_referrers(REPO, CAPTURED_ON, []) == []
    assert parse_paths(REPO, CAPTURED_ON, []) == []


def test_referrers_become_rows_dated_when_they_were_captured():
    assert parse_referrers(REPO, CAPTURED_ON, sample("referrers")) == [
        ReferrerSnapshot(REPO, CAPTURED_ON, "github.com", 29, 5),
        ReferrerSnapshot(REPO, CAPTURED_ON, "kimkhanghoang.github.io", 2, 2),
    ]


def test_paths_become_rows_dated_when_they_were_captured():
    rows = parse_paths(REPO, CAPTURED_ON, sample("paths"))

    assert len(rows) == 4
    assert rows[0] == PathSnapshot(
        REPO, CAPTURED_ON, "/KimKhangHoang/movie-mania", "Overview", 48, 6
    )


def test_the_client_sends_the_token_and_api_version(github_api):
    route = github_api.get(f"/repos/{REPO}/traffic/views").respond(json=sample("views"))

    with GitHubClient("secret-token") as client:
        payload = client.views(REPO)

    assert payload == sample("views")
    request = route.calls.last.request
    assert request.headers["Authorization"] == "Bearer secret-token"
    assert request.headers["X-GitHub-Api-Version"] == API_VERSION
    assert request.headers["Accept"] == "application/vnd.github+json"


def test_each_method_calls_its_own_endpoint(github_api):
    mock_all_endpoints(github_api)

    with GitHubClient("token") as client:
        assert client.views(REPO) == sample("views")
        assert client.clones(REPO) == sample("clones")
        assert client.referrers(REPO) == sample("referrers")
        assert client.paths(REPO) == sample("paths")


def test_a_refused_request_raises_with_githubs_message(github_api):
    github_api.get(f"/repos/{REPO}/traffic/views").respond(
        403, json={"message": "Resource not accessible by personal access token"}
    )

    with GitHubClient("secret-value") as client, pytest.raises(GitHubError) as error:
        client.views(REPO)

    assert error.value.status_code == 403
    assert "Resource not accessible by personal access token" in str(error.value)
    # The error ends up in logs, so it must never include the token itself.
    assert "secret-value" not in str(error.value)


def test_a_failure_without_json_still_raises(github_api):
    github_api.get(f"/repos/{REPO}/traffic/views").respond(502, text="Bad Gateway")

    with GitHubClient("token") as client, pytest.raises(GitHubError, match="502.*Bad Gateway"):
        client.views(REPO)


def test_archiving_saves_every_kind_of_row(db, github_api):
    mock_all_endpoints(github_api)

    with GitHubClient("token") as client:
        saved = archive_github(db, client, [REPO], CAPTURED_ON)

    # 14 days of views, 14 days of clones, 2 referrers and 4 paths.
    assert saved == 34
    per_kind = "select kind, count(*) from github_traffic_daily group by kind order by kind"
    assert db.execute(per_kind).fetchall() == [("clones", 14), ("views", 14)]
    assert db.execute("select count(*) from github_referrers_snapshot").fetchone() == (2,)
    assert db.execute("select count(*) from github_paths_snapshot").fetchone() == (4,)
    assert db.execute(
        "select count, uniques from github_traffic_daily where kind = 'views' and day = %s",
        (date(2026, 11, 1),),
    ).fetchone() == (25, 4)


def test_archiving_twice_leaves_the_same_rows(db, github_api):
    mock_all_endpoints(github_api)
    query = "select repo, day, kind, count, uniques from github_traffic_daily order by day, kind"

    with GitHubClient("token") as client:
        archive_github(db, client, [REPO], CAPTURED_ON)
        after_first_run = db.execute(query).fetchall()
        archive_github(db, client, [REPO], CAPTURED_ON)

    assert db.execute(query).fetchall() == after_first_run
    assert db.execute("select count(*) from github_referrers_snapshot").fetchone() == (2,)
    assert db.execute("select count(*) from github_paths_snapshot").fetchone() == (4,)


def test_every_repo_is_archived_under_its_own_name(db, github_api):
    mock_all_endpoints(github_api, "octocat/one")
    mock_all_endpoints(github_api, "octocat/two")

    with GitHubClient("token") as client:
        saved = archive_github(db, client, ["octocat/one", "octocat/two"], CAPTURED_ON)

    assert saved == 68
    repos = db.execute("select distinct repo from github_traffic_daily order by 1").fetchall()
    assert repos == [("octocat/one",), ("octocat/two",)]


def test_a_repo_that_fails_part_way_saves_nothing(db, github_api):
    github_api.get(f"/repos/{REPO}/traffic/views").respond(json=sample("views"))
    github_api.get(f"/repos/{REPO}/traffic/clones").respond(json=sample("clones"))
    github_api.get(f"/repos/{REPO}/traffic/popular/referrers").respond(json=sample("referrers"))
    github_api.get(f"/repos/{REPO}/traffic/popular/paths").mock(
        side_effect=httpx.ConnectTimeout("timed out")
    )

    with GitHubClient("token") as client, pytest.raises(PartialFailure):
        archive_github(db, client, [REPO], CAPTURED_ON)

    assert db.execute("select count(*) from github_traffic_daily").fetchone() == (0,)
    assert db.execute("select count(*) from github_referrers_snapshot").fetchone() == (0,)


def test_a_failing_repo_does_not_stop_the_others(db, github_api):
    github_api.get("/repos/octocat/one/traffic/views").respond(
        403, json={"message": "Resource not accessible by personal access token"}
    )
    mock_all_endpoints(github_api, "octocat/two")

    with GitHubClient("token") as client, pytest.raises(PartialFailure) as failure:
        archive_github(db, client, ["octocat/one", "octocat/two"], CAPTURED_ON)

    assert failure.value.rows_written == 34
    assert list(failure.value.failures) == ["octocat/one"]
    repos = db.execute("select distinct repo from github_traffic_daily").fetchall()
    assert repos == [("octocat/two",)]


def test_a_server_error_is_retried_before_giving_up(github_api, retry_pauses):
    route = github_api.get(f"/repos/{REPO}/traffic/views").mock(
        side_effect=[httpx.Response(503), httpx.Response(200, json=sample("views"))]
    )

    with GitHubClient("token") as client:
        assert client.views(REPO) == sample("views")

    assert route.call_count == 2
    assert retry_pauses == [1.0]
