"""Structured logs: one JSON object per line, each tagged with the run it belongs to."""

import json
import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import TextIO

# Attributes every log record has. Anything else came from `extra` and is written as a field.
_RECORD_ATTRIBUTES = frozenset(vars(logging.makeLogRecord({}))) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    """Formats each log record as a single line of JSON."""

    def __init__(self, run_id: str) -> None:
        super().__init__()
        self.run_id = run_id

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "event": record.getMessage(),
            "run_id": self.run_id,
        }
        entry |= {
            key: value for key, value in vars(record).items() if key not in _RECORD_ATTRIBUTES
        }
        if record.exc_info:
            entry["traceback"] = self.formatException(record.exc_info)
        # default=str covers values JSON has no type for, such as dates.
        return json.dumps(entry, default=str)


@contextmanager
def json_logging(run_id: str, stream: TextIO | None = None) -> Iterator[None]:
    """Write this package's log records as JSON lines until the block ends.

    Records go to stderr unless another stream is given. Only the package's own logger
    is changed, so the setup is undone cleanly when the block ends.
    """
    logger = logging.getLogger("stats_archiver")
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(JsonFormatter(run_id))
    previous_level = logger.level

    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        yield
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)
