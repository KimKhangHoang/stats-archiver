"""Archive GitHub traffic and GoatCounter visitor stats to Postgres."""

from importlib.metadata import version

# The version lives in pyproject.toml. Reading it from the installed package keeps one source.
__version__ = version("stats-archiver")
