-- Wasted pharmacy orders by clinic and month: orders that were cancelled because the
-- patient did not receive treatment (no-show or arrived-not-seen). These were pre-made
-- and could not be given.
select
    s.month,
    s.clinic_id,
    s.clinic_name,
    count(o.order_id) filter (where o.order_status = 'cancelled') as wasted_orders,
    count(o.order_id) as total_orders,
    round(
        count(o.order_id) filter (where o.order_status = 'cancelled')
        / nullif(count(o.order_id), 0),
        4
    ) as waste_rate
from {{ ref('int_month_clinic_spine') }} as s
left join {{ ref('fct_pharmacy_orders') }} as o
    on o.clinic_id = s.clinic_id and o.appointment_month = s.month
group by all
