-- Infusion wait time by clinic and month: minutes from check-in to chair start.
-- Completed visits with a valid wait only (missing check-in or check-in after chair start
-- are excluded and counted in visits_excluded).
select
    s.month,
    s.clinic_id,
    s.clinic_name,
    count(v.appointment_id) filter (where v.has_valid_wait) as visits_measured,
    count(v.appointment_id) filter (where not v.has_valid_wait) as visits_excluded,
    sum(v.wait_minutes) filter (where v.has_valid_wait) as total_wait_minutes,
    round(avg(v.wait_minutes) filter (where v.has_valid_wait), 1) as avg_wait_minutes,
    round(median(v.wait_minutes) filter (where v.has_valid_wait), 1) as median_wait_minutes,
    round(quantile_cont(v.wait_minutes, 0.9) filter (where v.has_valid_wait), 1)
        as p90_wait_minutes
from {{ ref('int_month_clinic_spine') }} as s
left join {{ ref('fct_infusion_visits') }} as v
    on v.clinic_id = s.clinic_id and v.appointment_month = s.month and v.is_completed
group by all
