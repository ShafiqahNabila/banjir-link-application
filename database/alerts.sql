-- BanjirLink migration 006: link public alerts to incidents, track withdrawals
-- Run once in Supabase SQL Editor (with nothing highlighted).
alter table public.alerts
  add column if not exists incident_id uuid references public.incidents(id),
  add column if not exists withdrawn_at timestamptz,
  add column if not exists officer_notes text check (char_length(officer_notes) <= 1000);

create index if not exists idx_alerts_published on public.alerts (status, published_at desc);
