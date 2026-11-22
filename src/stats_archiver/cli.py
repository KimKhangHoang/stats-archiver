"""Command line entry point."""

import argparse
import logging
import sys
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import psycopg

from stats_archiver import __version__, config, logs
from stats_archiver.db import connect
from stats_archiver.github import GitHubClient, archive_github
from stats_archiver.goatcounter import GoatCounterClient, archive_goatcounter
from stats_archiver.migrate import apply_migrations
from stats_archiver.runner import run_source

logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    """Describe the command line options."""
    parser = argparse.ArgumentParser(
        # Set explicitly so the name is the same however the program is started.
        prog="stats-archiver",
        description="Archive GitHub traffic and GoatCounter visitor stats to Postgres.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    commands = parser.add_subparsers(dest="command", title="commands")
    commands.add_parser(
        "migrate",
        help="apply database migrations that have not run yet",
        description="Apply database migrations that have not run yet. Reads DATABASE_URL.",
    )
    commands.add_parser(
        "run",
        help="collect the latest stats and save them",
        description=(
            "Collect the latest stats from GitHub and GoatCounter and save them. "
            "Reads DATABASE_URL, GH_TRAFFIC_TOKEN, GH_TRAFFIC_REPOS, GOATCOUNTER_SITES "
            "and a GOATCOUNTER_TOKEN_<SITE> for each site. Logs are written to stderr "
            "as JSON lines. Exits with 1 if any source failed."
        ),
    )
    return parser


def run_migrate() -> int:
    """Bring the database schema up to date."""
    with connect(config.database_url()) as conn:
        applied = apply_migrations(conn)

    if applied:
        for version in applied:
            print(f"applied {version}")
    else:
        print("database is already up to date")
    return 0


def run_archive() -> int:
    """Collect stats from each source, save them, and record each source in the runs table."""
    # Settings are read before anything is opened, so a missing one fails straight away.
    database_url = config.database_url()
    github = config.github_settings()
    goatcounter = config.goatcounter_settings()
    run_id = uuid.uuid4()
    now = datetime.now(UTC)

    def collect_github(conn: psycopg.Connection) -> int:
        with GitHubClient(github.token) as client:
            # GitHub reports traffic in UTC days, so the capture date is the UTC date as well.
            return archive_github(conn, client, github.repos, now.date())

    def collect_goatcounter(conn: psycopg.Connection) -> int:
        with GoatCounterClient(goatcounter.tokens) as client:
            return archive_goatcounter(conn, client, goatcounter.sites, now)

    with logs.json_logging(str(run_id)):
        logger.info("run started")
        try:
            with connect(database_url) as conn:
                # Both run whatever happens to the first, because a list evaluates every item.
                results = [
                    run_source(conn, run_id, "github", collect_github),
                    run_source(conn, run_id, "goatcounter", collect_goatcounter),
                ]
        except Exception:
            # Only reached when the database itself fails. Source errors are handled above.
            logger.exception("run failed")
            return 1

        failed = results.count(False)
        logger.info("run finished", extra={"failed_sources": failed})
    return 1 if failed else 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line interface and return the process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    commands = {"migrate": run_migrate, "run": run_archive}
    if args.command not in commands:
        parser.print_help()
        return 0

    try:
        return commands[args.command]()
    except config.ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
