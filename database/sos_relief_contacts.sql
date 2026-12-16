-- =====================================================================
-- BanjirLink migration 005: SOS, relief centres and emergency contacts
-- Run once in Supabase SQL Editor (with nothing highlighted).
-- =====================================================================

-- ---------- Emergency contacts (nationwide) ----------
delete from public.emergency_contacts where state_id is null;
insert into public.emergency_contacts (state_id, name, phone, category, sort_order) values
  (null, 'Emergency: police, ambulance, fire and rescue', '999', 'emergency', 1),
  (null, 'Emergency from a mobile phone (works without credit)', '112', 'emergency', 2),
  (null, 'Fire and Rescue (Bomba)', '994', 'fire_rescue', 3),
  (null, 'Civil Defence (APM)', '991', 'emergency', 4),
  (null, 'TNB electricity breakdown', '15454', 'other', 5);

-- ---------- MOCK relief centres (PPS) for the demo ----------
-- These are made-up sample centres placed near real towns. They are NOT real
-- relief centre data. In real use, admins would enter official PPS details.
insert into public.relief_centres (district_id, name, address, latitude, longitude, capacity, current_occupancy, status, contact_phone)
select d.id, c.name, c.address, c.lat, c.lng, c.cap, c.occ, c.status, c.phone
from (values
  ('Petaling',       'Dewan Serbaguna Seksyen 7 (sample)',     'Shah Alam, Selangor',      3.0738, 101.4890, 300, 45,  'open',   '03-0000 0001'),
  ('Klang',          'Dewan Orang Ramai Taman Klang (sample)', 'Klang, Selangor',          3.0449, 101.4456, 250, 250, 'full',   '03-0000 0002'),
  ('Klang',          'Sekolah Kebangsaan Klang Utama (sample)','Klang, Selangor',          3.0602, 101.4580, 400, 120, 'open',   '03-0000 0003'),
  ('Gombak',         'Dewan Komuniti Selayang (sample)',       'Selayang, Selangor',       3.2470, 101.6510, 200, 30,  'open',   '03-0000 0004'),
  ('Hulu Langat',    'Dewan Serbaguna Kajang (sample)',        'Kajang, Selangor',         2.9935, 101.7874, 350, 80,  'open',   '03-0000 0005'),
  ('Kuala Selangor', 'Sekolah Kebangsaan Kuala Selangor (sample)','Kuala Selangor, Selangor',3.3420, 101.2500, 300, 0, 'closed', '03-0000 0006'),
  ('Kota Bharu',     'Dewan Bandaraya Kota Bharu (sample)',    'Kota Bharu, Kelantan',     6.1254, 102.2381, 500, 210, 'open',   '09-000 0007'),
  ('Pasir Mas',      'Sekolah Kebangsaan Pasir Mas (sample)',  'Pasir Mas, Kelantan',      6.0493, 102.1395, 300, 300, 'full',   '09-000 0008'),
  ('Kuala Krai',     'Dewan Orang Ramai Kuala Krai (sample)',  'Kuala Krai, Kelantan',     5.5310, 102.2010, 400, 150, 'open',   '09-000 0009'),
  ('Tumpat',         'Dewan Komuniti Tumpat (sample)',         'Tumpat, Kelantan',         6.1980, 102.1710, 250, 20,  'open',   '09-000 0010')
) as c(district, name, address, lat, lng, cap, occ, status, phone)
join public.districts d on d.name = c.district;
