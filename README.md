# stats-archiver

[![CI](https://github.com/KimKhangHoang/stats-archiver/actions/workflows/ci.yml/badge.svg)](https://github.com/KimKhangHoang/stats-archiver/actions/workflows/ci.yml)
[![Archive stats](https://github.com/KimKhangHoang/stats-archiver/actions/workflows/archive.yml/badge.svg)](https://github.com/KimKhangHoang/stats-archiver/actions/workflows/archive.yml)

A scheduled job that collects visitor and traffic stats for my projects and keeps them in Postgres.

GitHub only keeps repository traffic (views, clones, referrers and popular paths) for 14 days. This job saves it every day, so the history outlives that window. It also collects daily visitors per page from GoatCounter, so both sources can be queried together in one database.

## How it works

```mermaid
flowchart LR
    schedule["GitHub Actions<br/>daily at 18:30 UTC"] --> image["Docker image<br/>stats-archiver"]
    image --> github["GitHub traffic API<br/>6 repos"]
    image --> goatcounter["GoatCounter API<br/>3 sites"]
    image --> db[("Postgres on Neon")]
```

Each day the [archive workflow](.github/workflows/archive.yml):

1. Builds the job's Docker image from the repository.
2. Runs `stats-archiver migrate`, which applies any SQL migrations that have not run yet.
3. Runs `stats-archiver run`, which for each source:
   - fetches the stats, retrying temporary failures
   - turns the responses into typed rows
   - saves them with upserts, one transaction per repo or site
   - records the outcome in the `runs` table
4. Fails the workflow run if any source failed, so a problem shows up as a red run.

## Tech stack

| Area | Tools |
| --- | --- |
| Language | Python 3.12 |
| Packaging | uv, with a committed lockfile |
| HTTP | httpx |
| Database | PostgreSQL, psycopg 3, plain SQL migrations |
| Tests | pytest, respx for mocking HTTP, a real Postgres for integration tests |
| Lint and format | ruff |
| Containers | Docker multi-stage build, Docker Compose for local development |
| CI and scheduling | GitHub Actions |
| Hosting | Neon (managed Postgres) |

## Data model

| Table | One row is | Key |
| --- | --- | --- |
| `github_traffic_daily` | Views or clones for one repo on one UTC day | repo, day, kind |
| `github_referrers_snapshot` | A referrer's 14-day total for one repo, as captured on one day | repo, captured_on, referrer |
| `github_paths_snapshot` | A popular path's 14-day total for one repo, as captured on one day | repo, captured_on, path |
| `goatcounter_daily` | Visitors to one page or event on one day | site, path, is_event, day |
| `runs` | The outcome of one source in one run: `succeeded`, `partial` or `failed` | id |

GitHub only reports referrers and popular paths as 14-day totals, so they are stored as dated snapshots rather than daily rows. The schema lives in [src/stats_archiver/migrations](src/stats_archiver/migrations).

## Design decisions

- **Idempotent loads.** Every write is an upsert on the table's natural key. The newest day from each API is usually incomplete, so later runs overwrite it with the final number, and running the job twice gives the same result as running it once.
- **Overlapping windows.** Each run re-fetches the last 14 days. Late or missed runs lose nothing as long as one succeeds within that window.
- **Failure isolation.** One failing repo or site does not stop the others, and one failing source does not stop the other. A source where only some items failed is recorded as `partial`, with the rows that were saved.
- **Retries.** Timeouts, dropped connections, rate limits and server errors are retried with exponential backoff, honouring `Retry-After`. Errors that would only fail again, such as a rejected token, fail straight away.
- **GoatCounter quirks.** GoatCounter counts days in the account's time zone, so a range that starts at midnight UTC cuts the first day short. The job asks for one extra day and drops the first one. Its first request with a token that has not been used for a day returns 404, so a 404 is retried as well. Requests are paced to stay under its rate limit.
- **Traceable runs.** Logs are JSON lines tagged with a run ID, and the same ID is stored on that run's rows in `runs`.
- **Safe migrations.** Each migration runs in its own transaction and is recorded in `schema_migrations`, so a failed file leaves nothing behind. An advisory lock stops two runs from migrating at once.
- **Secrets stay out.** Tokens come from environment variables, are passed to the container by name only, and are left out of logs and printed settings. The Docker build context is an allowlist, so `.env` can never reach the image, and the container runs as an unprivileged user.

## Running locally

You need [uv](https://docs.astral.sh/uv/) and Docker.

```sh
uv sync
cp .env.example .env          # then fill in the tokens
docker compose up -d --wait   # local Postgres
uv run --env-file .env stats-archiver migrate
uv run --env-file .env stats-archiver run
```

Or run the job's own image against the local database:

```sh
docker compose run --rm job migrate
docker compose run --rm job
```

Checks:

```sh
uv run ruff check
uv run ruff format --check
uv run pytest
```

Tests never call the live APIs. They use real API responses saved as fixtures in [tests/fixtures](tests/fixtures). Tests that need Postgres each get a fresh schema in the Compose database, and they are skipped with a message if it is not running.

## Configuration

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | Postgres connection string |
| `GH_TRAFFIC_TOKEN` | Fine-grained GitHub token with the Administration permission, read-only, on the tracked repos |
| `GH_TRAFFIC_REPOS` | Comma-separated `owner/name` list of repos to track |
| `GOATCOUNTER_SITES` | Comma-separated GoatCounter site codes |
| `GOATCOUNTER_TOKEN_<SITE>` | One token per site with the "Read statistics" permission, because a token only works within the account that created it |

[.env.example](.env.example) lists them all.

## Deployment

The [archive workflow](.github/workflows/archive.yml) runs daily and can also be started by hand from the Actions tab. It reads `DATABASE_URL` and the tokens from repository secrets, and `GH_TRAFFIC_REPOS` and `GOATCOUNTER_SITES` from repository variables.

Worth knowing when running it:

- **Scheduled runs can be late.** GitHub delays scheduled workflows when it is busy, sometimes by hours. The 14-day overlap makes this harmless.
- **Inactivity pauses the schedule.** GitHub disables scheduled workflows in a public repository after 60 days without activity. Re-enable it from the Actions tab.
- **Tokens expire.** When the GitHub token expires, the GitHub source fails until the `GH_TRAFFIC_TOKEN` secret is replaced.
- **Adding a GoatCounter site** needs the site code in `GOATCOUNTER_SITES`, a new `GOATCOUNTER_TOKEN_<SITE>` secret, and that secret added to the workflow's run step.

## Project layout

```
src/stats_archiver/
  cli.py          command line entry point: migrate and run
  config.py       settings from environment variables
  github.py       GitHub traffic client, parsing and loading
  goatcounter.py  GoatCounter client, parsing and loading
  retry.py        retries with backoff
  batch.py        per-repo and per-site failure isolation
  runner.py       runs one source and records it in the runs table
  store.py        upserts and run records
  migrate.py      migration runner
  migrations/     SQL migration files
  logs.py         JSON logging
tests/            unit and integration tests, with fixtures
scripts/          the script used to capture the sample responses
```

The original plan, the findings from exploring both APIs, and ideas for later are in [PLAN.md](PLAN.md).
