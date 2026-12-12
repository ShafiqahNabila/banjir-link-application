-- =====================================================================
-- BanjirLink migration 002: photo checks + storage bucket for report photos
-- Run once in Supabase SQL Editor (with nothing highlighted).
-- =====================================================================

-- Flag reports whose photo was already used in an earlier report
alter table public.reports
  add column if not exists photo_reused boolean not null default false;

-- Private bucket for report photos (max 5 MB, images only).
-- Private = no public links; officers will see photos through short-lived signed URLs.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('report-photos', 'report-photos', false, 5242880,
        array['image/jpeg', 'image/png', 'image/webp'])
on conflict (id) do nothing;
