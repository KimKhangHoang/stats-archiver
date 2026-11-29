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

Auth is a fine-grained personal access token limited to these repos, with the Administration repository permission set to read-only. The spike confirmed that this is the only permission the traffic endpoints need.

Findings from the spike:

- Views and clones come back as 14 daily entries stamped at midnight UTC. Days with no traffic are included with zero counts.
- When captured at 11:00 UTC the newest entry was the previous UTC day, so the current day may not appear until it is over.
- The top-level `uniques` covers the whole 14 days and is not the sum of the daily values.
- Requests pin `X-GitHub-Api-Version: 2026-03-10`.

### GoatCounter

Three sites, each with its own code:

- `kimkhanghoang` - this personal site
- `weatherwave` - WeatherWave
- `moviemania` - MovieMania

API base is `https://<code>.goatcounter.com/api/v0`, authenticated with a bearer token. It's rate limited to 4 requests a second, so requests should be paced and retried on HTTP 429.

Findings from the spike:

- A token only works within the GoatCounter account that created it. The token made on one site was rejected as unknown by the other two, so each site needs its own token with the "Read statistics" permission.
- `GET /stats/hits` with `start`, `end` and `limit` gives per-path daily counts in one call. Each path has a `stats` entry for every day in the range, including days with no visits, and its `daily` value is the count for that day.
- `limit` is capped at 100 paths per request, and `more` says whether there are others. Each further page excludes the paths already received with `exclude_paths`, which must be one comma-separated list of path IDs. Sent as repeated parameters, only the last ID is used and paging never finishes.
- Counts are visitors, not pageviews.
- Events come back in the same list as pages. They have `event` set to true and a name with no leading slash, such as `search`, and they are included in `total`. `goatcounter_daily` needs to either tell them apart or leave them out.
- The first request with a token that has not been used for 24 hours, or ever, returns 404 "not found", and the same request straight after succeeds. GoatCounter records a token's last use at most once a day, on exactly that request, which is the likely cause. A daily job hits this most days, so the client tries a 404 once more.
- Days are calendar days in the GoatCounter account's time zone (UTC+11 when tested), not UTC. A range given in UTC cuts the first and last day short, so those two days can come back with partial counts.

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
- `github_referrers_snapshot` - repo, captured_on, referrer, count, uniques. Primary key is repo + captured_on + referrer.
- `github_paths_snapshot` - repo, captured_on, path, title, count, uniques. Primary key is repo + captured_on + path.
- `goatcounter_daily` - site, path, is_event, day, count. Primary key is site + path + is_event + day. `is_event` separates GoatCounter events from pages, and `count` is visitors. Only days with at least one visitor get a row, because GoatCounter only lists paths that had visitors in the requested range.
- `runs` - id, run_id, source, status, started_at, finished_at, rows_written, error. One row per source per run, so failures are visible in the database as well as in the logs. `run_id` matches the run ID on every log line of that run.

Loads are upserts. The newest day from each API is usually partial, so later runs overwrite it with the final number. Running the job twice in a row must give the same result as running it once.

GitHub days are UTC and GoatCounter days follow the GoatCounter account's time zone, so the two sources do not cover the same 24 hours. For GoatCounter the first day of a requested range can be partial as well as the last. The load asks for one extra day and leaves out the first day of each response, so a partial count never overwrites a complete one.

Referrers and paths only come as 14-day totals, so they're stored as dated snapshots rather than daily rows.

## Where it runs

Recommended: a GitHub Actions workflow on a daily cron, writing to a free hosted Postgres such as Neon. My PC doesn't need to be on, and the 14-day window gives plenty of slack if a run fails.

Local development uses the Docker Compose Postgres.

Secrets (GitHub token, one GoatCounter token per site, database URL) live in a git-ignored `.env` locally and in Actions secrets in CI. A `.env.example` lists the names with no values.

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
- Optional data retention, such as deleting rows older than one or two years through a `RETENTION_DAYS` setting. Off by default, because deleted GitHub traffic can't be fetched again. Only worth adding if the hosted database's limits call for it.
- Scheduled backups, such as a weekly `pg_dump` from a workflow, kept outside the hosted database. Free tiers keep little or no backup history, and the archive becomes the only copy of anything older than 14 days.
- Build the job's image once per merge to `main`, push it to GitHub Container Registry (GHCR) tagged with the commit, and have the daily run pull that exact image instead of building it each time.

## Out of scope

- Dashboards or charts in the first version
- Tracking repos I don't own
- Any user-facing auth

## Working agreement

- One branch per milestone or feature, with a prefix such as `feat/`, `fix/` or `chore/`.
- Small, single-line conventional commits, made feature by feature.
- Nothing is pushed until I ask. I push, open PRs and merge myself.
- No tokens, `.env` files or real API responses with private data in the repo.
