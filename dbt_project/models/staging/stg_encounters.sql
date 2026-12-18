-- Synthea encounters for oncology-cohort patients (2022-12-01 onward).
-- Fix: Synthea stores UTC timestamps; operations tables use local clock time. Convert to
-- local time so encounters can be compared with appointments.
select
    id as encounter_id,
    patient as patient_id,
    organization as organization_id,
    provider as provider_id,
    encounterclass as encounter_class,
    code as encounter_code,
    description as encounter_description,
    timezone('{{ var("local_time_zone") }}', start) as start_time,
    timezone('{{ var("local_time_zone") }}', stop) as stop_time,
    reasondescription as reason_description
from {{ source('raw', 'encounters') }}
