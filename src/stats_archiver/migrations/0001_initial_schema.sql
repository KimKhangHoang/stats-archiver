-- Daily repository traffic from GitHub. GitHub only keeps 14 days, so this is the long-term copy.
-- "day" is a UTC day.
create table github_traffic_daily (
    repo       text        not null,
    day        date        not null,
    kind       text        not null check (kind in ('views', 'clones')),
    count      integer     not null check (count >= 0),
    uniques    integer     not null check (uniques >= 0),
    fetched_at timestamptz not null default now(),
    primary key (repo, day, kind)
);

-- GitHub reports referrers only as a total for the last 14 days, not per day.
-- Each row is that total as it stood on the day it was captured.
create table github_referrers_snapshot (
    repo        text        not null,
    captured_on date        not null,
    referrer    text        not null,
    count       integer     not null check (count >= 0),
    uniques     integer     not null check (uniques >= 0),
    fetched_at  timestamptz not null default now(),
    primary key (repo, captured_on, referrer)
);

-- Popular paths are also a 14-day total, stored the same way as referrers.
create table github_paths_snapshot (
    repo        text        not null,
    captured_on date        not null,
    path        text        not null,
    title       text        not null,
    count       integer     not null check (count >= 0),
    uniques     integer     not null check (uniques >= 0),
    fetched_at  timestamptz not null default now(),
    primary key (repo, captured_on, path)
);

-- Daily visitors per path from GoatCounter.
-- "day" is a calendar day in the GoatCounter account's time zone, not UTC.
-- "count" is visitors, not pageviews.
-- GoatCounter returns events in the same list as pages, so is_event tells them apart.
create table goatcounter_daily (
    site       text        not null,
    path       text        not null,
    is_event   boolean     not null default false,
    day        date        not null,
    count      integer     not null check (count >= 0),
    fetched_at timestamptz not null default now(),
    primary key (site, path, is_event, day)
);

-- One row per source for each run of the job, so failures show up in the database as well as the logs.
create table runs (
    id           bigint generated always as identity primary key,
    source       text        not null check (source in ('github', 'goatcounter')),
    status       text        not null check (status in ('running', 'succeeded', 'failed')),
    started_at   timestamptz not null default now(),
    finished_at  timestamptz,
    rows_written integer     not null default 0 check (rows_written >= 0),
    error        text
);
