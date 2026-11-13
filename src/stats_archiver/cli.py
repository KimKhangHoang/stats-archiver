"""Command line entry point."""

import argparse
from collections.abc import Sequence

from stats_archiver import __version__


def build_parser() -> argparse.ArgumentParser:
    """Describe the command line options."""
    parser = argparse.ArgumentParser(
        # Set explicitly so the name is the same however the program is started.
        prog="stats-archiver",
        description="Archive GitHub traffic and GoatCounter visitor stats to Postgres.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line interface and return the process exit code."""
    parser = build_parser()
    parser.parse_args(argv)

    # There are no commands yet. Later milestones add them, so for now show the help.
    parser.print_help()
    return 0
