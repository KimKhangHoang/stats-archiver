import logging

import httpx
import pytest

from stats_archiver.retry import MAX_ATTEMPTS, MAX_DELAY_SECONDS, send_with_retries

TARGET = "test request"


def outcomes(*results):
    """A stand-in for sending a request that gives each result in turn and counts the calls."""
    remaining = list(results)

    def send() -> httpx.Response:
        send.calls += 1
        result = remaining.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    send.calls = 0
    return send


def test_a_success_is_returned_straight_away(retry_pauses):
    send = outcomes(httpx.Response(200))

    assert send_with_retries(send, TARGET).status_code == 200
    assert send.calls == 1
    assert retry_pauses == []


def test_a_server_error_is_tried_again(retry_pauses):
    send = outcomes(httpx.Response(503), httpx.Response(200))

    assert send_with_retries(send, TARGET).status_code == 200
    assert send.calls == 2
    assert retry_pauses == [1.0]


def test_the_pause_doubles_after_each_failure(retry_pauses):
    send = outcomes(
        httpx.Response(502), httpx.Response(500), httpx.Response(429), httpx.Response(200)
    )

    assert send_with_retries(send, TARGET).status_code == 200
    assert retry_pauses == [1.0, 2.0, 4.0]


def test_the_last_answer_is_returned_once_attempts_run_out(retry_pauses):
    send = outcomes(*[httpx.Response(503)] * MAX_ATTEMPTS)

    assert send_with_retries(send, TARGET).status_code == 503
    assert send.calls == MAX_ATTEMPTS
    assert len(retry_pauses) == MAX_ATTEMPTS - 1


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_an_error_that_would_fail_again_is_returned_straight_away(status, retry_pauses):
    send = outcomes(httpx.Response(status))

    assert send_with_retries(send, TARGET).status_code == status
    assert retry_pauses == []


def test_a_caller_can_add_statuses_to_retry(retry_pauses):
    send = outcomes(httpx.Response(404), httpx.Response(200))

    assert send_with_retries(send, TARGET, retry_statuses={404}).status_code == 200
    assert send.calls == 2


def test_a_timeout_is_tried_again(retry_pauses):
    send = outcomes(httpx.ConnectTimeout("timed out"), httpx.Response(200))

    assert send_with_retries(send, TARGET).status_code == 200
    assert retry_pauses == [1.0]


def test_a_timeout_every_time_is_raised_once_attempts_run_out(retry_pauses):
    send = outcomes(*[httpx.ReadTimeout("timed out") for _ in range(MAX_ATTEMPTS)])

    with pytest.raises(httpx.ReadTimeout):
        send_with_retries(send, TARGET)
    assert send.calls == MAX_ATTEMPTS


def test_an_error_that_is_not_temporary_is_raised_straight_away(retry_pauses):
    send = outcomes(httpx.UnsupportedProtocol("not http"))

    with pytest.raises(httpx.UnsupportedProtocol):
        send_with_retries(send, TARGET)
    assert send.calls == 1


@pytest.mark.parametrize(
    ("header", "expected_pause"),
    [
        ("7", 7.0),
        ("100000", MAX_DELAY_SECONDS),
        # A date, a negative number or nonsense falls back to the normal pause.
        ("Wed, 18 Nov 2026 10:00:00 GMT", 1.0),
        ("-5", 1.0),
        ("soon", 1.0),
    ],
)
def test_the_servers_retry_after_header_is_respected(header, expected_pause, retry_pauses):
    send = outcomes(httpx.Response(429, headers={"Retry-After": header}), httpx.Response(200))

    send_with_retries(send, TARGET)

    assert retry_pauses == [expected_pause]


def test_each_retry_is_logged(caplog):
    send = outcomes(httpx.Response(503), httpx.Response(200))

    with caplog.at_level(logging.WARNING, logger="stats_archiver.retry"):
        send_with_retries(send, TARGET)

    [record] = caplog.records
    assert record.getMessage() == "retrying request"
    assert (record.target, record.attempt, record.reason, record.delay_seconds) == (
        TARGET,
        1,
        "status 503",
        1.0,
    )
