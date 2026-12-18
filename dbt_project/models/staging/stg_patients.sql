-- Synthea patients. Direct identifiers were already dropped at load time.
select
    id as patient_id,
    birthdate as birth_date,
    deathdate as death_date,
    gender,
    race,
    ethnicity,
    marital as marital_status,
    city,
    county,
    state,
    zip
from {{ source('raw', 'patients') }}
