-- Clinic reference table. No fixes needed (readiness report: usable as is).
select
    clinic_id,
    clinic_name,
    site,
    chairs_available,
    ({{ var('clinic_close_hour') }} - {{ var('clinic_open_hour') }}) * 60 as open_minutes_per_day
from {{ source('raw', 'clinics') }}
