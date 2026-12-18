-- One row per infusion appointment (cleaned), with outcome flags. This is the main table
-- for questions about visits, wait times and no-shows.
select
    a.appointment_id,
    a.patient_id,
    p.cancer_type,
    a.clinic_id,
    a.clinic_name,
    a.site,
    a.scheduled_start,
    a.appointment_date,
    a.appointment_month,
    a.appointment_weekday,
    a.check_in_time,
    a.chair_start_time,
    a.chair_end_time,
    a.status,
    a.regimen,
    a.cycle_number,
    a.rescheduled_from_id,
    a.wait_minutes,
    a.has_valid_wait,
    a.chair_minutes,
    a.status = 'completed' as is_completed,
    a.status = 'no_show' as is_no_show,
    a.status = 'cancelled' as is_cancelled,
    a.status = 'rescheduled' as is_rescheduled,
    a.status = 'arrived_not_seen' as is_arrived_not_seen,
    -- Visits the clinic expected to happen that day (see metric_no_show_rate).
    a.status in ('completed', 'no_show', 'arrived_not_seen') as is_expected_visit,
    a.status = 'completed'
        and date_diff('minute', a.scheduled_start, a.chair_start_time) <= 30 as is_on_time_start
from {{ ref('stg_infusion_appointments') }} as a
left join {{ ref('dim_oncology_patients') }} as p using (patient_id)
