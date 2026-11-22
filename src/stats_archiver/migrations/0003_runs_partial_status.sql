-- Adds "partial": some repos or sites failed and the rest were saved.
alter table runs drop constraint runs_status_check;
alter table runs add constraint runs_status_check
    check (status in ('running', 'succeeded', 'partial', 'failed'));
