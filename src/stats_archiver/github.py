"""Collect repository traffic from GitHub and save it.

GitHub only keeps traffic for 14 days, so anything not saved inside that window
is gone. There are three steps here: a client that calls the four traffic
endpoints, functions that turn the responses into rows, and a function that
saves those rows.
"""

from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

import httpx
import psycopg

from stats_archiver import store
from stats_archiver.batch import archive_each
from stats_archiver.models import PathSnapshot, ReferrerSnapshot, TrafficDay, TrafficKind
from stats_archiver.retry import send_with_retries

API_URL = "https://api.github.com"
API_VERSION = "2026-03-10"
TIMEOUT_SECONDS = 30


class GitHubError(Exception):
    """GitHub answered with something other than success."""

    def __init__(self, status_code: int, message: str, url: str) -> None:
        super().__init__(f"GitHub returned {status_code} for {url}: {message}")
        self.status_code = status_code
        self.message = message


class GitHubClient:
    """Calls the traffic endpoints with a fine-grained personal access token.

    The token needs the Administration repository permission, read-only, on
    each repo it is asked about.
    """

    def __init__(
        self, token: str, *, base_url: str = API_URL, timeout: float = TIMEOUT_SECONDS
    ) -> None:
        self._http = httpx.Client(
            base_url=base_url,
            timeout=timeout,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                # Pinning the version keeps the response shapes from changing unannounced.
                "X-GitHub-Api-Version": API_VERSION,
            },
        )

    def __enter__(self) -> "GitHubClient":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def _get(self, repo: str, endpoint: str) -> Any:
        path = f"/repos/{repo}/traffic/{endpoint}"
        response = send_with_retries(lambda: self._http.get(path), target=f"GitHub {path}")
        if response.status_code != httpx.codes.OK:
            raise GitHubError(response.status_code, _error_message(response), str(response.url))
        return response.json()

    def views(self, repo: str) -> dict:
        """Daily views for the last 14 days."""
        return self._get(repo, "views")

    def clones(self, repo: str) -> dict:
        """Daily clones for the last 14 days."""
        return self._get(repo, "clones")

    def referrers(self, repo: str) -> list:
        """The top 10 referrers over the last 14 days."""
        return self._get(repo, "popular/referrers")

    def paths(self, repo: str) -> list:
        """The top 10 paths over the last 14 days."""
        return self._get(repo, "popular/paths")


def _error_message(response: httpx.Response) -> str:
    """Pull GitHub's explanation out of a failed response."""
    try:
        return str(response.json()["message"])
    except (ValueError, KeyError, TypeError):
        return response.text[:200] or "no message"


def parse_traffic(repo: str, kind: TrafficKind, payload: dict) -> list[TrafficDay]:
    """Turn a views or clones response into one row per day.

    The daily entries sit under a key named after the kind. Timestamps are
    midnight UTC, so only the date part is kept. Days with no traffic are
    included by GitHub and are kept, so a zero is recorded and not left unknown.
    """
    return [
        TrafficDay(
            repo=repo,
            day=datetime.fromisoformat(entry["timestamp"]).date(),
            kind=kind,
            count=entry["count"],
            uniques=entry["uniques"],
        )
        for entry in payload[kind]
    ]


def parse_referrers(repo: str, captured_on: date, payload: list) -> list[ReferrerSnapshot]:
    """Turn a referrers response into one row per referrer."""
    return [
        ReferrerSnapshot(
            repo=repo,
            captured_on=captured_on,
            referrer=entry["referrer"],
            count=entry["count"],
            uniques=entry["uniques"],
        )
        for entry in payload
    ]


def parse_paths(repo: str, captured_on: date, payload: list) -> list[PathSnapshot]:
    """Turn a popular paths response into one row per path."""
    return [
        PathSnapshot(
            repo=repo,
            captured_on=captured_on,
            path=entry["path"],
            title=entry["title"],
            count=entry["count"],
            uniques=entry["uniques"],
        )
        for entry in payload
    ]


def archive_repo(
    conn: psycopg.Connection, client: GitHubClient, repo: str, captured_on: date
) -> int:
    """Fetch and save all traffic for one repo, and return the number of rows saved.

    Everything is fetched before anything is saved, and the saves share one
    transaction. A repo is therefore stored completely or not at all.
    """
    traffic = parse_traffic(repo, "views", client.views(repo))
    traffic += parse_traffic(repo, "clones", client.clones(repo))
    referrers = parse_referrers(repo, captured_on, client.referrers(repo))
    paths = parse_paths(repo, captured_on, client.paths(repo))

    with conn.transaction():
        saved = store.upsert_traffic(conn, traffic)
        saved += store.upsert_referrers(conn, referrers)
        saved += store.upsert_paths(conn, paths)
    return saved


def archive_github(
    conn: psycopg.Connection, client: GitHubClient, repos: Iterable[str], captured_on: date
) -> int:
    """Fetch and save traffic for every repo, and return the number of rows saved.

    `captured_on` is the date recorded against the referrer and path totals. A repo that
    fails does not stop the rest. If any failed, PartialFailure is raised at the end.
    """
    return archive_each(repos, lambda repo: archive_repo(conn, client, repo, captured_on))
