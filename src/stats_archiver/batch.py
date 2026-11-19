"""Archive several repos or sites so that one failure does not stop the rest."""

import logging
from collections.abc import Callable, Iterable

logger = logging.getLogger(__name__)


def describe(exc: BaseException) -> str:
    """A one-line description of an error, falling back to its type when it has no message."""
    return str(exc) or type(exc).__name__


class PartialFailure(Exception):
    """Some repos or sites failed. The others were saved."""

    def __init__(self, rows_written: int, failures: dict[str, Exception]) -> None:
        details = "; ".join(f"{name}: {describe(exc)}" for name, exc in failures.items())
        super().__init__(f"{len(failures)} failed: {details}")
        self.rows_written = rows_written
        self.failures = failures


def archive_each(names: Iterable[str], archive_one: Callable[[str], int]) -> int:
    """Run archive_one for every name and return the total number of rows saved.

    A failure is logged and the next name is tried. If any failed, PartialFailure is
    raised once all of them have been tried, carrying the number of rows that were saved.
    """
    rows_written = 0
    failures: dict[str, Exception] = {}
    for name in names:
        try:
            rows_written += archive_one(name)
        except Exception as exc:
            logger.warning(
                "item failed", extra={"item": name, "error": describe(exc)}, exc_info=True
            )
            failures[name] = exc

    if failures:
        raise PartialFailure(rows_written, failures)
    return rows_written
