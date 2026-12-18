-- One row per infusion appointment, cleaned.
-- Fixes (see docs/data_readiness_report.md):
--   1. clinic_name spelled two ways -> mapped to clinic_id via a normalized name.
--   2. Undocumented status 'ANS' -> 'arrived_not_seen' (assumed meaning; pending data owner).
--      Kept as its own status: it is neither a completed visit nor a no-show.
--   3. Missing check-in -> wait_minutes is null, has_valid_wait = false.
--   4. Check-in after chair start -> wait_minutes is null, has_valid_wait = false.
--      Times are kept as recorded; only the derived wait is suppressed.
with source as (
    select * from {{ source('raw', 'infusion_appointments') }}
),

-- Normalize names by lower-casing, removing spaces and the trailing 'ctr'/'center'
-- abbreviation, then match to the clinic table the same way.
normalized as (
    select
        *,
        regexp_replace(
            replace(lower(clinic_name), ' ', ''), '(ctr|center)$', ''
        ) as clinic_key
    from source
),

clinics as (
    select
        clinic_id,
        clinic_name as clinic_name_official,
        site,
        replace(lower(clinic_name), ' ', '') as clinic_key
    from {{ source('raw', 'clinics') }}
)

select
    a.appointment_id,
    a.patient_id,
    c.clinic_id,
    c.clinic_name_official as clinic_name,
    c.site,
    a.clinic_name as clinic_name_as_recorded,
    a.scheduled_start,
    cast(a.scheduled_start as date) as appointment_date,
    cast(date_trunc('month', a.scheduled_start) as date) as appointment_month,
    dayname(a.scheduled_start) as appointment_weekday,
    a.check_in_time,
    a.chair_start_time,
    a.chair_end_time,
    case when a.status = 'ANS' then 'arrived_not_seen' else a.status end as status,
    a.status as status_as_recorded,
    a.regimen,
    a.cycle_number,
    a.rescheduled_from_id,
    a.check_in_time is not null
        and a.chair_start_time is not null
        and a.check_in_time <= a.chair_start_time as has_valid_wait,
    case
        when a.check_in_time <= a.chair_start_time
            then date_diff('minute', a.check_in_time, a.chair_start_time)
    end as wait_minutes,
    case
        when a.chair_end_time >= a.chair_start_time
            then date_diff('minute', a.chair_start_time, a.chair_end_time)
    end as chair_minutes
from normalized as a
left join clinics as c on a.clinic_key = c.clinic_key
