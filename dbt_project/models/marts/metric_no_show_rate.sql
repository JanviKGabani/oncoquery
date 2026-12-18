-- No-show rate by clinic and month.
-- no_show_rate = no_shows / expected_visits, where expected_visits = completed + no_show
-- + arrived_not_seen. Cancelled and rescheduled appointments are excluded from the
-- denominator because the clinic was told in advance.
select
    s.month,
    s.clinic_id,
    s.clinic_name,
    count(v.appointment_id) filter (where v.is_no_show) as no_shows,
    count(v.appointment_id) filter (where v.is_expected_visit) as expected_visits,
    round(
        count(v.appointment_id) filter (where v.is_no_show)
        / nullif(count(v.appointment_id) filter (where v.is_expected_visit), 0),
        4
    ) as no_show_rate
from {{ ref('int_month_clinic_spine') }} as s
left join {{ ref('fct_infusion_visits') }} as v
    on v.clinic_id = s.clinic_id and v.appointment_month = s.month
group by all
