-- On-time start rate by clinic and month: completed visits whose chair start was within
-- 30 minutes after the scheduled start, divided by all completed visits.
select
    s.month,
    s.clinic_id,
    s.clinic_name,
    count(v.appointment_id) filter (where v.is_on_time_start) as on_time_starts,
    count(v.appointment_id) as completed_visits,
    round(
        count(v.appointment_id) filter (where v.is_on_time_start)
        / nullif(count(v.appointment_id), 0),
        4
    ) as on_time_start_rate
from {{ ref('int_month_clinic_spine') }} as s
left join {{ ref('fct_infusion_visits') }} as v
    on v.clinic_id = s.clinic_id and v.appointment_month = s.month and v.is_completed
group by all
