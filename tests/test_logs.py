import io
import json
import logging
from datetime import date

from stats_archiver.logs import json_logging

RUN_ID = "run-123"


def lines(stream: io.StringIO) -> list[dict]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def test_each_record_is_one_line_of_json_tagged_with_the_run():
    stream = io.StringIO()

    with json_logging(RUN_ID, stream):
        logging.getLogger("stats_archiver.example").info(
            "source finished", extra={"source": "github", "rows_written": 34}
        )

    [entry] = lines(stream)
    assert entry["event"] == "source finished"
    assert entry["level"] == "info"
    assert entry["logger"] == "stats_archiver.example"
    assert entry["run_id"] == RUN_ID
    assert entry["source"] == "github"
    assert entry["rows_written"] == 34
    assert entry["time"].endswith("+00:00")
    # Only the chosen fields are written, not every attribute of the log record.
    assert "pathname" not in entry


def test_a_traceback_is_included_for_errors():
    stream = io.StringIO()

    with json_logging(RUN_ID, stream):
        try:
            raise ValueError("bad value")
        except ValueError:
            logging.getLogger("stats_archiver").exception("source failed")

    [entry] = lines(stream)
    assert entry["level"] == "error"
    assert "ValueError: bad value" in entry["traceback"]


def test_values_json_cannot_hold_are_written_as_text():
    stream = io.StringIO()

    with json_logging(RUN_ID, stream):
        logging.getLogger("stats_archiver").info("captured", extra={"day": date(2026, 11, 18)})

    assert lines(stream)[0]["day"] == "2026-11-18"


def test_logging_goes_back_to_how_it_was_after_the_block():
    logger = logging.getLogger("stats_archiver")
    handlers_before, level_before = list(logger.handlers), logger.level
    stream = io.StringIO()

    with json_logging(RUN_ID, stream):
        pass
    logger.info("after the block")

    assert logger.handlers == handlers_before
    assert logger.level == level_before
    assert stream.getvalue() == ""
