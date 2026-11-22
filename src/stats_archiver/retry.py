"""Retry HTTP requests that fail for reasons that usually pass on their own."""

import logging
from collections.abc import Callable, Collection
from time import sleep

import httpx

logger = logging.getLogger(__name__)

# Rate limits and server-side errors usually clear up after a short wait.
RETRY_STATUSES: frozenset[int] = frozenset({429, 500, 502, 503, 504})
# Timeouts and dropped connections are tried again too.
RETRY_ERRORS = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)

MAX_ATTEMPTS = 4
FIRST_DELAY_SECONDS = 1.0
MAX_DELAY_SECONDS = 60.0


def send_with_retries(
    send: Callable[[], httpx.Response],
    target: str,
    *,
    retry_statuses: Collection[int] = RETRY_STATUSES,
) -> httpx.Response:
    """Send a request, and send it again after a pause if it fails in a way that usually passes.

    The pause starts at FIRST_DELAY_SECONDS and doubles after each failed attempt, unless
    the server says how long to wait. Any other answer, including an error that would only
    fail again, is returned straight away for the caller to deal with. After MAX_ATTEMPTS,
    the last answer is returned or the last error raised.

    `target` names the request in the log, for example "GitHub /repos/owner/name/traffic/views".
    """
    attempt = 1
    while True:
        try:
            response = send()
        except RETRY_ERRORS as exc:
            if attempt >= MAX_ATTEMPTS:
                raise
            reason = type(exc).__name__
            delay = _backoff(attempt)
        else:
            if response.status_code not in retry_statuses or attempt >= MAX_ATTEMPTS:
                return response
            reason = f"status {response.status_code}"
            delay = _server_delay(response) or _backoff(attempt)

        logger.warning(
            "retrying request",
            extra={"target": target, "attempt": attempt, "reason": reason, "delay_seconds": delay},
        )
        sleep(delay)
        attempt += 1


def _backoff(attempt: int) -> float:
    """1, 2, 4, 8 and so on seconds, up to MAX_DELAY_SECONDS."""
    return min(FIRST_DELAY_SECONDS * 2 ** (attempt - 1), MAX_DELAY_SECONDS)


def _server_delay(response: httpx.Response) -> float | None:
    """The wait the server asked for in its Retry-After header, if it gave one in seconds."""
    try:
        seconds = float(response.headers["Retry-After"])
    except (KeyError, ValueError):
        return None
    if seconds <= 0:
        return None
    return min(seconds, MAX_DELAY_SECONDS)
