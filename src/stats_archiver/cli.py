"""Command line entry point."""

import argparse
import os
import sys
from collections.abc import Sequence

from stats_archiver import __version__
from stats_archiver.db import connect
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
    return parser


def run_migrate() -> int:
    """Bring the database schema up to date."""
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        print("DATABASE_URL is not set.", file=sys.stderr)
        return 2

    with connect(database_url) as conn:
        applied = apply_migrations(conn)

    if applied:
        for version in applied:
            print(f"applied {version}")
    else:
        print("database is already up to date")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line interface and return the process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "migrate":
        return run_migrate()

    parser.print_help()
    return 0
