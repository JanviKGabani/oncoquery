-- Cancellations and reschedules by clinic and month.
-- cancellation_rate = cancelled / all scheduled appointments in the month.
-- reschedule_rate = rescheduled / all scheduled appointments in the month.
select
    s.month,
    s.clinic_id,
    s.clinic_name,
    count(v.appointment_id) as scheduled_appointments,
    count(v.appointment_id) filter (where v.is_cancelled) as cancellations,
    count(v.appointment_id) filter (where v.is_rescheduled) as reschedules,
    round(
        count(v.appointment_id) filter (where v.is_cancelled) / nullif(count(v.appointment_id), 0),
        4
    ) as cancellation_rate,
    round(
        count(v.appointment_id) filter (where v.is_rescheduled) / nullif(count(v.appointment_id), 0),
        4
    ) as reschedule_rate
from {{ ref('int_month_clinic_spine') }} as s
left join {{ ref('fct_infusion_visits') }} as v
    on v.clinic_id = s.clinic_id and v.appointment_month = s.month
group by all
