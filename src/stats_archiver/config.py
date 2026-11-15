"""Settings read from environment variables.

Locally they come from a git-ignored .env file, for example through
`uv run --env-file .env`. In CI they come from Actions secrets.
"""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

REPO_PATTERN = re.compile(r"[\w.-]+/[\w.-]+")


class ConfigError(Exception):
    """A setting is missing or not usable."""


@dataclass(frozen=True)
class GitHubSettings:
    token: str
    repos: tuple[str, ...]


def _required(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is not set.")
    return value


def _as_list(value: str) -> list[str]:
    """Split a comma-separated value, ignoring blanks."""
    return [item.strip() for item in value.split(",") if item.strip()]


def database_url(env: Mapping[str, str] = os.environ) -> str:
    """The Postgres connection string."""
    return _required(env, "DATABASE_URL")


def github_settings(env: Mapping[str, str] = os.environ) -> GitHubSettings:
    """The GitHub token and the repos to collect traffic for."""
    token = _required(env, "GH_TRAFFIC_TOKEN")
    repos = _as_list(_required(env, "GH_TRAFFIC_REPOS"))
    if not repos:
        # A value made only of commas and spaces has no repos in it.
        raise ConfigError("GH_TRAFFIC_REPOS is not set.")

    invalid = [repo for repo in repos if not REPO_PATTERN.fullmatch(repo)]
    if invalid:
        raise ConfigError(f"GH_TRAFFIC_REPOS entries must look like owner/name: {invalid}")
    return GitHubSettings(token=token, repos=tuple(repos))
