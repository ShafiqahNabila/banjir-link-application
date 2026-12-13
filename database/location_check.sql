-- BanjirLink migration 004: does the GPS location match the chosen district?
-- Run once in Supabase SQL Editor (with nothing highlighted).
alter table public.reports
  add column if not exists location_check text
    check (location_check in ('match', 'mismatch', 'unknown')),
  add column if not exists location_found text;
