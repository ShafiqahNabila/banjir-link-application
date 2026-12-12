-- =====================================================================
-- BanjirLink database schema (Supabase / PostgreSQL)
-- Run once in Supabase: SQL Editor -> New query -> paste -> Run
-- =====================================================================

-- ---------- Helper: keep updated_at current ----------
create or replace function public.set_updated_at()
returns trigger
language plpgsql
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

-- ---------- Areas ----------
create table public.states (
  id    smallserial primary key,
  name  text not null unique
);

create table public.districts (
  id        serial primary key,
  state_id  smallint not null references public.states(id),
  name      text not null,
  latitude  double precision,
  longitude double precision,
  unique (state_id, name)
);

-- ---------- Users (extra details on top of Supabase Auth) ----------
create table public.profiles (
  id            uuid primary key references auth.users(id) on delete cascade,
  full_name     text check (char_length(full_name) <= 100),
  phone         text check (char_length(phone) <= 20),
  role          text not null default 'resident'
                check (role in ('resident', 'officer', 'admin')),
  district_id   int references public.districts(id),   -- officer's assigned district
  trust_score   int not null default 50 check (trust_score between 0 and 100),
  is_suspended  boolean not null default false,
  last_sos_at   timestamptz,                           -- for SOS cooldown
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now()
);

-- Create a profile automatically when someone signs up
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  insert into public.profiles (id, full_name)
  values (new.id, left(new.raw_user_meta_data ->> 'full_name', 100));
  return new;
end;
$$;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

-- ---------- Incidents (one real-world event, many reports) ----------
create table public.incidents (
  id                  uuid primary key default gen_random_uuid(),
  district_id         int not null references public.districts(id),
  title               text check (char_length(title) <= 200),
  latitude            double precision not null check (latitude between -90 and 90),
  longitude           double precision not null check (longitude between -180 and 180),
  priority            text not null default 'medium'
                      check (priority in ('critical', 'high', 'medium', 'low')),
  priority_reason     text,
  priority_confirmed  boolean not null default false,   -- set true only by an officer
  confidence          text not null default 'low'
                      check (confidence in ('low', 'medium', 'high')),
  status              text not null default 'reported'
                      check (status in ('reported', 'verified', 'in_progress', 'resolved', 'rejected')),
  is_sos              boolean not null default false,
  assigned_to         uuid references public.profiles(id),
  report_count        int not null default 1 check (report_count >= 0),
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now()
);

-- ---------- Reports (what residents send) ----------
create table public.reports (
  id                    uuid primary key default gen_random_uuid(),
  user_id               uuid not null references public.profiles(id),
  incident_id           uuid references public.incidents(id),
  district_id           int not null references public.districts(id),
  description           text not null check (char_length(description) between 1 and 2000),
  photo_path            text,                 -- path in Supabase Storage
  photo_hash            text,                 -- fingerprint to catch reused photos
  latitude              double precision check (latitude between -90 and 90),
  longitude             double precision check (longitude between -180 and 180),
  is_sos                boolean not null default false,
  ai_status             text not null default 'pending'
                        check (ai_status in ('pending', 'done', 'failed')),
  ai_extracted          jsonb,                -- water level, vulnerable people, needs...
  ai_priority           text check (ai_priority in ('critical', 'high', 'medium', 'low')),
  ai_reason             text,
  ai_photo_shows_flood  boolean,
  weather_warning_match boolean,              -- was there a rain warning for this district?
  created_at            timestamptz not null default now()
);

-- ---------- Relief centres (PPS) ----------
create table public.relief_centres (
  id                 serial primary key,
  district_id        int not null references public.districts(id),
  name               text not null check (char_length(name) <= 200),
  address            text,
  latitude           double precision not null,
  longitude          double precision not null,
  capacity           int not null default 0 check (capacity >= 0),
  current_occupancy  int not null default 0 check (current_occupancy >= 0),
  status             text not null default 'closed'
                     check (status in ('open', 'full', 'closed')),
  contact_phone      text,
  updated_at         timestamptz not null default now()
);

-- ---------- Emergency contacts ----------
create table public.emergency_contacts (
  id          serial primary key,
  state_id    smallint references public.states(id),   -- null = applies nationwide
  name        text not null,
  phone       text not null,
  category    text not null default 'other'
              check (category in ('emergency', 'fire_rescue', 'police', 'medical', 'welfare', 'district_office', 'other')),
  sort_order  int not null default 100
);

-- ---------- Public alerts (AI drafts, officer approves) ----------
create table public.alerts (
  id            uuid primary key default gen_random_uuid(),
  district_id   int not null references public.districts(id),
  title_en      text not null,
  body_en       text not null,
  title_bm      text not null,
  body_bm       text not null,
  status        text not null default 'draft'
                check (status in ('draft', 'published', 'withdrawn')),
  ai_drafted    boolean not null default true,
  created_by    uuid references public.profiles(id),
  approved_by   uuid references public.profiles(id),
  published_at  timestamptz,
  created_at    timestamptz not null default now()
);

-- ---------- MET Malaysia weather warnings (cached from data.gov.my) ----------
create table public.weather_warnings (
  id            serial primary key,
  issued_at     timestamptz not null,
  valid_from    timestamptz,
  valid_to      timestamptz,
  title_en      text not null,
  title_bm      text,
  text_en       text,
  text_bm       text,
  is_rain       boolean not null default false,
  district_ids  int[] not null default '{}',   -- filled in by the AI from the warning text
  fetched_at    timestamptz not null default now(),
  unique (issued_at, title_en)
);

-- ---------- Audit log (who did what, when) ----------
create table public.audit_logs (
  id           bigserial primary key,
  actor_id     uuid references public.profiles(id),
  action       text not null,          -- e.g. 'incident.priority_changed'
  entity_type  text,                   -- e.g. 'incident'
  entity_id    text,
  details      jsonb,
  ip_address   text,
  created_at   timestamptz not null default now()
);

-- ---------- updated_at triggers ----------
create trigger trg_profiles_updated   before update on public.profiles
  for each row execute function public.set_updated_at();
create trigger trg_incidents_updated  before update on public.incidents
  for each row execute function public.set_updated_at();
create trigger trg_relief_updated     before update on public.relief_centres
  for each row execute function public.set_updated_at();

-- ---------- Indexes (speed up the queries we run most) ----------
create index idx_reports_user_time      on public.reports (user_id, created_at desc);   -- rate limits
create index idx_reports_district_time  on public.reports (district_id, created_at desc);
create index idx_reports_photo_hash     on public.reports (photo_hash);                 -- reused photos
create index idx_reports_incident       on public.reports (incident_id);
create index idx_incidents_dashboard    on public.incidents (district_id, status, priority);
create index idx_relief_district        on public.relief_centres (district_id, status);
create index idx_alerts_district        on public.alerts (district_id, status);
create index idx_audit_time             on public.audit_logs (created_at desc);

-- ---------- Security: Row Level Security ----------
-- RLS is ON with no policies, so the public "anon" key cannot read or write
-- any table directly. Only our FastAPI backend (using the service_role key,
-- kept secret on the server) can access data, and it checks roles itself.
alter table public.states             enable row level security;
alter table public.districts          enable row level security;
alter table public.profiles           enable row level security;
alter table public.incidents          enable row level security;
alter table public.reports            enable row level security;
alter table public.relief_centres     enable row level security;
alter table public.emergency_contacts enable row level security;
alter table public.alerts             enable row level security;
alter table public.weather_warnings   enable row level security;
alter table public.audit_logs         enable row level security;

-- ---------- Starter data ----------
insert into public.states (name) values ('Selangor'), ('Kelantan');

insert into public.districts (state_id, name)
select s.id, d.name
from public.states s
join (values
  ('Selangor', 'Petaling'), ('Selangor', 'Klang'), ('Selangor', 'Gombak'),
  ('Selangor', 'Hulu Langat'), ('Selangor', 'Hulu Selangor'), ('Selangor', 'Kuala Langat'),
  ('Selangor', 'Kuala Selangor'), ('Selangor', 'Sabak Bernam'), ('Selangor', 'Sepang'),
  ('Kelantan', 'Kota Bharu'), ('Kelantan', 'Pasir Mas'), ('Kelantan', 'Tumpat'),
  ('Kelantan', 'Pasir Puteh'), ('Kelantan', 'Bachok'), ('Kelantan', 'Kuala Krai'),
  ('Kelantan', 'Machang'), ('Kelantan', 'Tanah Merah'), ('Kelantan', 'Jeli'),
  ('Kelantan', 'Gua Musang')
) as d(state_name, name) on d.state_name = s.name;

insert into public.emergency_contacts (state_id, name, phone, category, sort_order)
values (null, 'Emergency (Police, Ambulance, Fire)', '999', 'emergency', 1);
-- Add more contacts (Bomba, district offices, JKM) after checking official sources.

-- Let the BanjirLink server (service_role) use our tables
grant usage on schema public to service_role;
grant select, insert, update, delete on all tables in schema public to service_role;
grant usage, select on all sequences in schema public to service_role;

-- Apply the same to any tables we create later
alter default privileges in schema public
  grant select, insert, update, delete on tables to service_role;
alter default privileges in schema public
  grant usage, select on sequences to service_role;