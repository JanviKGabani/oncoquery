select clinic_id, clinic_name, site, chairs_available, open_minutes_per_day
from {{ ref('stg_clinics') }}
