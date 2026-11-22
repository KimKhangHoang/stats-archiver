-- Ties each row to the run that wrote it. Every log line of that run carries the same ID,
-- so a failed row can be matched with its logs.
-- It is left nullable so this migration also works on a table that already has rows.
alter table runs add column run_id uuid;
