# Stats archiver plan

## Goal

A scheduled Python job that collects visitor and traffic stats for my projects and keeps them in Postgres, so the history outlives the source's retention window.

GitHub only keeps repository traffic (views, clones, referrers, popular paths) for 14 days. Anything not saved inside that window is gone.

GoatCounter keeps its own history, so the value there is having everything in one database I can query together, not rescuing lost data.

This is also a portfolio piece aimed at integration, backend and automation roles. It should show the habits those roles look for: talking to third-party APIs, a real database schema, idempotent loads, retries, structured logs, tests, Docker and CI.

## Sources

### GitHub traffic

Repos to track (configurable list, not hard-coded):

- `KimKhangHoang/portfolio`
- `KimKhangHoang/weather-wave`
- `KimKhangHoang/movie-mania`
- `KimKhangHoang/FizzBuzz`
- `KimKhangHoang/Quizzle`
- `KimKhangHoang/employee-management`

Endpoints:

- `GET /repos/{owner}/{repo}/traffic/views` - daily views and unique visitors, last 14 days
- `GET /repos/{owner}/{repo}/traffic/clones` - daily clones and unique cloners, last 14 days
- `GET /repos/{owner}/{repo}/traffic/popular/referrers` - top 10 referrers, 14-day total only
- `GET /repos/{owner}/{repo}/traffic/popular/paths` - top 10 paths, 14-day total only

Auth is a fine-grained personal access token limited to these repos with read-only access. Confirm the exact permission the traffic endpoints need during the spike (expected: Administration, read).

### GoatCounter

Three sites, each with its own code:

- `kimkhanghoang` - this personal site
- `weatherwave` - WeatherWave
- `moviemania` - MovieMania

API base is `https://<code>.goatcounter.com/api/v0`, authenticated with a bearer token. It's rate limited, so requests should be paced and retried on HTTP 429.

To confirm during the spike:

- whether one API key can read all three sites or each site needs its own
- which endpoint gives per-path daily counts most simply (`/stats/hits` with a date range is the likely one)

## Stack

- Python 3.12
- `uv` for the virtual environment, dependencies and lockfile (needs installing first)
- `httpx` for HTTP, with `respx` to mock it in tests
- `psycopg` 3 for Postgres, with plain SQL migration files applied in order
- `pytest` for tests, `ruff` for linting and formatting
- Standard library `logging` with a JSON formatter for structured logs
- Docker Compose for a local Postgres, and a Dockerfile for the job itself
- GitHub Actions for CI on every push and for the daily scheduled run

## Data model (first pass)

- `github_traffic_daily` - repo, day, kind (`views` or `clones`), count, uniques, fetched_at. Primary key is repo + day + kind.
- `github_referrers_snapshot` - repo, captured_on, referrer, count, uniques
- `github_paths_snapshot` - repo, captured_on, path, title, count, uniques
- `goatcounter_daily` - site, path, day, count. Primary key is site + path + day.
- `runs` - id, started_at, finished_at, source, status, rows_written, error. One row per source per run, so failures are visible in the database as well as in the logs.

Loads are upserts. The newest day from each API is usually partial, so later runs overwrite it with the final number. Running the job twice in a row must give the same result as running it once.

Referrers and paths only come as 14-day totals, so they're stored as dated snapshots rather than daily rows.

## Where it runs

Recommended: a GitHub Actions workflow on a daily cron, writing to a free hosted Postgres such as Neon. My PC doesn't need to be on, and the 14-day window gives plenty of slack if a run fails.

Local development uses the Docker Compose Postgres.

Secrets (GitHub token, GoatCounter key, database URL) live in a git-ignored `.env` locally and in Actions secrets in CI. A `.env.example` lists the names with no values.

## Milestones

Each milestone is its own branch and PR.

1. **Spike.** Create the tokens, call each endpoint by hand, and save trimmed sample responses as test fixtures. Settle the open questions above.
2. **Skeleton.** `pyproject.toml`, package layout, ruff, pytest, a CLI entry point (`python -m stats_archiver`) and a CI workflow that lints and tests.
3. **Database.** Docker Compose Postgres, migration files, a small migration runner, and the upsert layer with integration tests against a real Postgres (a service container in CI).
4. **GitHub traffic.** Client, parsing into typed records, and loading. Unit tests use the fixtures, with no live calls.
5. **GoatCounter.** Same shape as the GitHub source.
6. **Reliability.** Retries with backoff on timeouts, 5xx and 429. JSON logs with a run id. The `runs` table. One failing source must not stop the other.
7. **Schedule.** Dockerfile for the job, the daily Actions workflow, hosted Postgres and secrets. Then a manual run to check it end to end.
8. **README.** What it does, how to run it locally, the schema, and a short "what I learned".

## Later, not in the first version

- A small read-only Flask API or a static weekly summary over the archived data
- Terraform for the hosted database and Actions secrets
- Alerts when a run fails (for example, opening a GitHub issue)
- Backfilling GoatCounter history from its CSV export

## Out of scope

- Dashboards or charts in the first version
- Tracking repos I don't own
- Any user-facing auth

## Working agreement

- One branch per milestone or feature, with a prefix such as `feat/`, `fix/` or `chore/`.
- Small, single-line conventional commits, made feature by feature.
- Nothing is pushed until I ask. I push, open PRs and merge myself.
- No tokens, `.env` files or real API responses with private data in the repo.
