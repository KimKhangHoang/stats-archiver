"""Run one source and record how it went."""

import logging
from collections.abc import Callable
from uuid import UUID

import psycopg

from stats_archiver import store
from stats_archiver.batch import ItemsFailed, describe

logger = logging.getLogger(__name__)


def run_source(
    conn: psycopg.Connection,
    run_id: UUID,
    source: str,
    collect: Callable[[psycopg.Connection], int],
) -> bool:
    """Collect one source, record the outcome in the runs table, and report whether it worked.

    An error is recorded and logged instead of raised, so one failing source does not
    stop the others. When only some repos or sites failed, the source is recorded as
    partial and the rows saved for the rest are counted.
    """
    row_id = store.start_run(conn, run_id, source)
    logger.info("source started", extra={"source": source})

    try:
        rows_written = collect(conn)
    except Exception as exc:
        outcome: store.RunOutcome = "failed"
        rows_written = 0
        if isinstance(exc, ItemsFailed):
            rows_written = exc.rows_written
            if not exc.all_failed:
                outcome = "partial"

        store.finish_run(conn, row_id, outcome, rows_written, error=describe(exc))
        logger.error(
            "source partly failed" if outcome == "partial" else "source failed",
            extra={
                "source": source,
                "status": outcome,
                "rows_written": rows_written,
                "error": describe(exc),
            },
            # Each repo or site that failed has already been logged with its own traceback.
            exc_info=not isinstance(exc, ItemsFailed),
        )
        return False

    store.finish_run(conn, row_id, "succeeded", rows_written)
    logger.info("source finished", extra={"source": source, "rows_written": rows_written})
    return True
