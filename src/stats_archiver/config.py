"""Settings read from environment variables.

Locally they come from a git-ignored .env file, for example through
`uv run --env-file .env`. In CI they come from Actions secrets.
"""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

REPO_PATTERN = re.compile(r"[\w.-]+/[\w.-]+")
# A GoatCounter site code is the first part of <code>.goatcounter.com.
SITE_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]*")


class ConfigError(Exception):
    """A setting is missing or not usable."""


# Tokens are left out of each repr, so printing or logging the settings cannot leak them.


@dataclass(frozen=True)
class GitHubSettings:
    token: str = field(repr=False)
    repos: tuple[str, ...]


@dataclass(frozen=True)
class GoatCounterSettings:
    sites: tuple[str, ...]
    # Each site's API token, keyed by site code.
    tokens: Mapping[str, str] = field(repr=False)


def _required(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is not set.")
    return value


def _required_list(env: Mapping[str, str], name: str) -> list[str]:
    """Read a comma-separated setting, ignoring blanks. At least one item is needed."""
    items = [item.strip() for item in env.get(name, "").split(",") if item.strip()]
    if not items:
        raise ConfigError(f"{name} is not set.")
    return items


def database_url(env: Mapping[str, str] = os.environ) -> str:
    """The Postgres connection string."""
    return _required(env, "DATABASE_URL")


def github_settings(env: Mapping[str, str] = os.environ) -> GitHubSettings:
    """The GitHub token and the repos to collect traffic for."""
    token = _required(env, "GH_TRAFFIC_TOKEN")
    repos = _required_list(env, "GH_TRAFFIC_REPOS")

    invalid = [repo for repo in repos if not REPO_PATTERN.fullmatch(repo)]
    if invalid:
        raise ConfigError(f"GH_TRAFFIC_REPOS entries must look like owner/name: {invalid}")
    return GitHubSettings(token=token, repos=tuple(repos))


def goatcounter_token_name(site: str) -> str:
    """The environment variable that holds a site's API token, such as GOATCOUNTER_TOKEN_MYSITE."""
    return "GOATCOUNTER_TOKEN_" + site.upper().replace("-", "_")


def goatcounter_settings(env: Mapping[str, str] = os.environ) -> GoatCounterSettings:
    """The GoatCounter sites to collect from, each with its own API token.

    A token only works within the GoatCounter account that created it, and each
    site is its own account, so every site needs a token of its own.
    """
    sites = _required_list(env, "GOATCOUNTER_SITES")

    # The site code becomes part of the hostname the token is sent to, so only plain codes pass.
    invalid = [site for site in sites if not SITE_PATTERN.fullmatch(site)]
    if invalid:
        raise ConfigError(f"GOATCOUNTER_SITES entries must be lowercase site codes: {invalid}")

    tokens = {site: _required(env, goatcounter_token_name(site)) for site in sites}
    return GoatCounterSettings(sites=tuple(tokens), tokens=tokens)
