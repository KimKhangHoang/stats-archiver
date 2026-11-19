"""Collect visitor counts from GoatCounter and save them.

Each site is its own GoatCounter account with its own API token. For every site,
the client asks for visitors per page and event with a breakdown by day, the
counts are turned into rows, and the rows are saved.
"""

from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime, timedelta
from time import monotonic, sleep
from typing import Any

import httpx
import psycopg

from stats_archiver import retry, store
from stats_archiver.batch import archive_each
from stats_archiver.models import GoatCounterDay

API_URL = "https://{site}.goatcounter.com/api/v0"
TIMEOUT_SECONDS = 30
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

# The most paths GoatCounter sends in one response.
PAGE_SIZE = 100

# GoatCounter allows 4 requests a second, so requests are kept at least this far apart.
MIN_INTERVAL_SECONDS = 0.25

# The first request with a token that has not been used for a day has come back as
# 404 "not found" every time it has been seen, and the same request straight after has
# succeeded. GoatCounter records the token's last use on that request, which is the
# likely cause. So a 404 is retried like a server error.
RETRY_STATUSES = retry.RETRY_STATUSES | {httpx.codes.NOT_FOUND}

# How many complete days each run asks for. Runs overlap, which is harmless because a
# day saved again is overwritten, and it means a few missed runs lose nothing.
DAYS = 14


class GoatCounterError(Exception):
    """GoatCounter answered with an error, or with something that could not be used."""

    def __init__(self, site: str, message: str, status_code: int | None = None) -> None:
        if status_code is None:
            super().__init__(f"GoatCounter request for {site} failed: {message}")
        else:
            super().__init__(f"GoatCounter returned {status_code} for {site}: {message}")
        self.site = site
        self.status_code = status_code


class GoatCounterClient:
    """Calls the GoatCounter API for one or more sites.

    Each site needs its own token with the "Read statistics" permission, because a
    token only works within the GoatCounter account that created it.
    """

    def __init__(
        self,
        tokens: Mapping[str, str],
        *,
        timeout: float = TIMEOUT_SECONDS,
        min_interval: float = MIN_INTERVAL_SECONDS,
    ) -> None:
        self._tokens = dict(tokens)
        self._min_interval = min_interval
        self._last_request_at: float | None = None
        self._http = httpx.Client(timeout=timeout)

    def __enter__(self) -> "GoatCounterClient":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def _wait_for_turn(self) -> None:
        """Pause if needed, so requests stay under GoatCounter's rate limit."""
        if self._last_request_at is not None:
            remaining = self._min_interval - (monotonic() - self._last_request_at)
            if remaining > 0:
                sleep(remaining)
        self._last_request_at = monotonic()

    def _send(self, site: str, path: str, params: dict[str, Any]) -> httpx.Response:
        self._wait_for_turn()
        return self._http.get(
            API_URL.format(site=site) + path,
            params=params,
            headers={
                "Authorization": f"Bearer {self._tokens[site]}",
                "Content-Type": "application/json",
            },
        )

    def _get(self, site: str, path: str, params: dict[str, Any]) -> Any:
        response = retry.send_with_retries(
            lambda: self._send(site, path, params),
            target=f"GoatCounter {site} {path}",
            retry_statuses=RETRY_STATUSES,
        )
        if response.status_code != httpx.codes.OK:
            raise GoatCounterError(site, _error_message(response), response.status_code)
        return response.json()

    def hits(self, site: str, start: datetime, end: datetime) -> list[dict]:
        """Visitors per page and event between two times, each with a breakdown by day.

        GoatCounter sends at most PAGE_SIZE paths at a time, busiest first, and says
        whether there are more. Each further request excludes the paths already received.
        """
        params: dict[str, Any] = {
            "start": start.astimezone(UTC).strftime(TIME_FORMAT),
            "end": end.astimezone(UTC).strftime(TIME_FORMAT),
            "limit": PAGE_SIZE,
        }
        hits: list[dict] = []
        while True:
            if hits:
                # GoatCounter needs the IDs as one comma-separated value. Sent as
                # repeated parameters, only the last one is used.
                params["exclude_paths"] = ",".join(str(hit["path_id"]) for hit in hits)
            page = self._get(site, "/stats/hits", params)

            received = {hit["path_id"] for hit in hits}
            new = [hit for hit in page["hits"] if hit["path_id"] not in received]
            hits.extend(new)

            if not page["more"]:
                return hits
            if not new:
                # Asking again would get the same answer, so stop instead of looping forever.
                raise GoatCounterError(site, "more paths were reported, but none of them were new")


def _error_message(response: httpx.Response) -> str:
    """Pull GoatCounter's explanation out of a failed response."""
    try:
        data = response.json()
    except ValueError:
        return response.text[:200] or "no message"

    if isinstance(data, dict):
        # A single message comes in "error", and messages per field come in "errors".
        for key in ("error", "errors"):
            if key in data:
                return str(data[key])
    return str(data)[:200]


def parse_hits(site: str, hits: list[dict]) -> list[GoatCounterDay]:
    """Turn GoatCounter's counts into one row per page or event per day with visitors.

    The first day in the response is left out. GoatCounter counts days in the
    account's time zone while the requested range starts at midnight UTC, so the
    first day is usually only partly covered. Saving it could overwrite a complete
    count with a smaller one.

    Days without visitors are left out too. GoatCounter only lists paths that had
    visitors in the range, so zeros could only ever be stored for some of them. A
    missing row means nobody visited.
    """
    # Worked out from every day in the response, including days without visitors.
    days = {stat["day"] for hit in hits for stat in hit["stats"]}
    if not days:
        return []
    first_day = min(days)  # ISO dates sort in date order

    return [
        GoatCounterDay(
            site=site,
            path=hit["path"],
            is_event=hit["event"],
            day=date.fromisoformat(stat["day"]),
            count=stat["daily"],
        )
        for hit in hits
        for stat in hit["stats"]
        if stat["day"] != first_day and stat["daily"] > 0
    ]


def request_window(now: datetime) -> tuple[datetime, datetime]:
    """The time range a run asks GoatCounter for, in UTC.

    It ends at the start of the current hour, because GoatCounter wants whole hours.
    It starts at midnight UTC, DAYS + 1 days earlier. The extra day makes up for the
    first day that parse_hits leaves out.
    """
    end = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    start = end.replace(hour=0) - timedelta(days=DAYS + 1)
    return start, end


def archive_site(
    conn: psycopg.Connection, client: GoatCounterClient, site: str, now: datetime
) -> int:
    """Fetch and save the visitor counts for one site, and return the number of rows saved.

    Every page is fetched before anything is saved, and the save is one transaction.
    A site is therefore stored completely or not at all.
    """
    start, end = request_window(now)
    rows = parse_hits(site, client.hits(site, start, end))
    return store.upsert_goatcounter(conn, rows)


def archive_goatcounter(
    conn: psycopg.Connection, client: GoatCounterClient, sites: Iterable[str], now: datetime
) -> int:
    """Fetch and save visitor counts for every site, and return the number of rows saved.

    A site that fails does not stop the rest. If any failed, PartialFailure is raised at the end.
    """
    return archive_each(sites, lambda site: archive_site(conn, client, site, now))
