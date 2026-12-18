-- Appointment counts by clinic and month, by outcome.
-- scheduled_appointments counts every appointment row, including rescheduled originals
-- and their replacements (each is a separate booking).
select
    s.month,
    s.clinic_id,
    s.clinic_name,
    count(v.appointment_id) as scheduled_appointments,
    count(v.appointment_id) filter (where v.is_completed) as completed_visits,
    count(v.appointment_id) filter (where v.is_no_show) as no_shows,
    count(v.appointment_id) filter (where v.is_cancelled) as cancellations,
    count(v.appointment_id) filter (where v.is_rescheduled) as reschedules,
    count(v.appointment_id) filter (where v.is_arrived_not_seen) as arrived_not_seen
from {{ ref('int_month_clinic_spine') }} as s
left join {{ ref('fct_infusion_visits') }} as v
    on v.clinic_id = s.clinic_id and v.appointment_month = s.month
group by all
