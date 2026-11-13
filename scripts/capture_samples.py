# /// script
# requires-python = ">=3.12"
# dependencies = ["httpx"]
# ///
"""Call each stats endpoint once and save the raw responses.

This is the milestone 1 spike. It makes the same requests the archiver will make,
prints the status and rate limit for each one, and writes every response body to a
folder so the shapes can be inspected and trimmed into test fixtures.

The raw responses hold real traffic data, so the output folder must be outside the
repository.

Usage:

    uv run --env-file .env scripts/capture_samples.py --out <folder outside the repo>

Add --source github or --source goatcounter to call only one of them.
"""

import argparse
import json
import os
import re
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent
TIMEOUT_SECONDS = 30

GITHUB_API = "https://api.github.com"
GITHUB_API_VERSION = "2026-03-10"
GITHUB_ENDPOINTS = {
    "views": "traffic/views",
    "clones": "traffic/clones",
    "referrers": "traffic/popular/referrers",
    "paths": "traffic/popular/paths",
}
GITHUB_RATE_HEADERS = ("x-ratelimit-remaining", "x-ratelimit-limit")
GITHUB_REPO_PATTERN = re.compile(r"[\w.-]+/[\w.-]+")

# GoatCounter allows 4 requests a second. Pausing between calls stays well under that.
GOATCOUNTER_PAUSE_SECONDS = 0.5
GOATCOUNTER_DAYS = 14
# The most paths GoatCounter returns in one response.
GOATCOUNTER_PAGE_SIZE = 100
GOATCOUNTER_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
GOATCOUNTER_RATE_HEADERS = ("x-rate-limit-remaining", "x-rate-limit-limit", "x-rate-limit-reset")
# The site code becomes part of the hostname the token is sent to, so it is checked first.
GOATCOUNTER_SITE_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]*")


def env_list(name: str) -> list[str]:
    """Read a comma-separated environment variable as a list, ignoring blanks."""
    return [item.strip() for item in os.environ.get(name, "").split(",") if item.strip()]


def goatcounter_token_name(site: str) -> str:
    """Name of the environment variable that holds a site's API token."""
    return "GOATCOUNTER_TOKEN_" + site.upper().replace("-", "_")


def describe(response: httpx.Response) -> str:
    """Summarise a response body in a few words without printing its contents."""
    try:
        data = response.json()
    except ValueError:
        return f"{len(response.content)} bytes, not JSON"

    if isinstance(data, list):
        return f"list of {len(data)}"
    if isinstance(data, dict):
        parts = []
        for key, value in data.items():
            if isinstance(value, list):
                parts.append(f"{key}[{len(value)}]")
            elif isinstance(value, bool | int) or value is None:
                parts.append(f"{key}={value}")
            else:
                # Strings and nested objects can hold private details, so only the name is shown.
                parts.append(key)
        return ", ".join(parts)
    return type(data).__name__


def error_text(response: httpx.Response) -> str:
    """Pull the error message out of a failed response."""
    try:
        data = response.json()
    except ValueError:
        return response.text[:200]

    if isinstance(data, dict):
        # GitHub uses "message". GoatCounter uses "error" or "errors".
        for key in ("message", "error", "errors"):
            if key in data:
                return str(data[key])
    return str(data)[:200]


def save(folder: Path, name: str, response: httpx.Response) -> Path:
    """Write a response body to disk, pretty-printed when it is JSON."""
    folder.mkdir(parents=True, exist_ok=True)
    # Failed responses get the status in the file name so they are never mistaken for a good sample.
    stem = name if response.is_success else f"{name}.{response.status_code}"
    try:
        body = json.dumps(response.json(), indent=2, ensure_ascii=False) + "\n"
        path = folder / f"{stem}.json"
    except ValueError:
        body = response.text
        path = folder / f"{stem}.txt"
    path.write_text(body, encoding="utf-8")
    return path


def fetch(
    client: httpx.Client,
    url: str,
    folder: Path,
    name: str,
    rate_headers: tuple[str, ...],
    params: dict | None = None,
    headers: dict | None = None,
) -> bool:
    """Make one GET request, print a one-line summary and save the body."""
    try:
        response = client.get(url, params=params, headers=headers)
    except httpx.HTTPError as exc:
        print(f"    {name:<18} failed  {type(exc).__name__}: {exc}")
        return False

    save(folder, name, response)
    detail = describe(response) if response.is_success else error_text(response)
    rate = " ".join(
        f"{header}={response.headers[header]}"
        for header in rate_headers
        if header in response.headers
    )
    print(f"    {name:<18} {response.status_code}  {detail}  [{rate}]")
    return response.is_success


def capture_github(out: Path) -> bool:
    """Call the four traffic endpoints for every tracked repo."""
    token = os.environ.get("GH_TRAFFIC_TOKEN", "").strip()
    repos = env_list("GH_TRAFFIC_REPOS")
    if not token or not repos:
        print("GitHub: skipped. Set GH_TRAFFIC_TOKEN and GH_TRAFFIC_REPOS in .env first.")
        return False

    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": GITHUB_API_VERSION,
    }
    ok = True
    print(f"GitHub traffic, API version {GITHUB_API_VERSION}")
    with httpx.Client(base_url=GITHUB_API, headers=headers, timeout=TIMEOUT_SECONDS) as client:
        for repo in repos:
            print(f"  {repo}")
            if not GITHUB_REPO_PATTERN.fullmatch(repo):
                print("    skipped, expected owner/name")
                ok = False
                continue
            folder = out.joinpath("github", *repo.split("/"))
            for name, path in GITHUB_ENDPOINTS.items():
                ok &= fetch(client, f"/repos/{repo}/{path}", folder, name, GITHUB_RATE_HEADERS)
    print(f"  saved under {out / 'github'}")
    return ok


def capture_goatcounter(out: Path) -> bool:
    """Call the per-path stats endpoint for every site."""
    sites = env_list("GOATCOUNTER_SITES")
    if not sites:
        print("GoatCounter: skipped. Set GOATCOUNTER_SITES in .env first.")
        return False

    # GoatCounter asks for times rounded to the hour. It reports days in the account's
    # time zone, so a window given in UTC cuts the first and last day short.
    end = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    start = (end - timedelta(days=GOATCOUNTER_DAYS)).replace(hour=0)
    params = {
        "start": start.strftime(GOATCOUNTER_TIME_FORMAT),
        "end": end.strftime(GOATCOUNTER_TIME_FORMAT),
        "limit": GOATCOUNTER_PAGE_SIZE,
    }

    ok = True
    print(f"GoatCounter, {params['start']} to {params['end']}")
    with httpx.Client(timeout=TIMEOUT_SECONDS) as client:
        for site in sites:
            print(f"  {site}")
            if not GOATCOUNTER_SITE_PATTERN.fullmatch(site):
                print("    skipped, not a valid site code")
                ok = False
                continue
            # A token only works within the GoatCounter account that created it,
            # and each site is its own account, so each site has its own token.
            token_name = goatcounter_token_name(site)
            token = os.environ.get(token_name, "").strip()
            if not token:
                print(f"    skipped, set {token_name} in .env first")
                ok = False
                continue
            ok &= fetch(
                client,
                f"https://{site}.goatcounter.com/api/v0/stats/hits",
                out / "goatcounter" / site,
                "stats_hits",
                GOATCOUNTER_RATE_HEADERS,
                params=params,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            )
            time.sleep(GOATCOUNTER_PAUSE_SECONDS)
    print(f"  saved under {out / 'goatcounter'}")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Call each stats endpoint once and save the raw responses."
    )
    parser.add_argument(
        "--out",
        required=True,
        type=Path,
        help="folder to write the responses to, outside the repository",
    )
    parser.add_argument(
        "--source",
        choices=("all", "github", "goatcounter"),
        default="all",
        help="which source to call (default: all)",
    )
    args = parser.parse_args()

    out = args.out.resolve()
    if out.is_relative_to(REPO_ROOT):
        parser.error("--out must be outside the repository, the raw responses hold private data")

    ok = True
    if args.source in ("all", "github"):
        ok &= capture_github(out)
    if args.source in ("all", "goatcounter"):
        ok &= capture_goatcounter(out)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
