"""Command line entry point."""

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime

from stats_archiver import __version__, config
from stats_archiver.db import connect
from stats_archiver.github import GitHubClient, archive_github
from stats_archiver.migrate import apply_migrations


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
            "Collect the latest stats and save them. "
            "Reads DATABASE_URL, GH_TRAFFIC_TOKEN and GH_TRAFFIC_REPOS."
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
    """Collect stats from each source and save them."""
    # Settings are read before anything is opened, so a missing one fails straight away.
    database_url = config.database_url()
    github = config.github_settings()

    # GitHub reports traffic in UTC days, so the capture date is the UTC date as well.
    captured_on = datetime.now(UTC).date()

    with connect(database_url) as conn, GitHubClient(github.token) as client:
        saved = archive_github(conn, client, github.repos, captured_on)
    print(f"github: saved {saved} rows from {len(github.repos)} repos")
    return 0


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
