-- =====================================================================
-- BanjirLink migration 003: incidents for the officer dashboard
-- Run once in Supabase SQL Editor (with nothing highlighted).
-- =====================================================================

-- Reports without GPS still become incidents (shown in the list, not on the map)
alter table public.incidents alter column latitude  drop not null;
alter table public.incidents alter column longitude drop not null;

alter table public.incidents
  add column if not exists last_report_at timestamptz not null default now();

-- Find reports that haven't been grouped into an incident yet
create index if not exists idx_reports_no_incident
  on public.reports (created_at) where incident_id is null;
