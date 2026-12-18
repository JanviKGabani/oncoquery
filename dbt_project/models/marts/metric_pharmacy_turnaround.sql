-- Pharmacy turnaround by clinic and month: minutes from order to dispense.
-- Dispensed, same-day orders only (placed on the visit day after check-in). Pre-made
-- orders are prepared a day ahead and don't delay the patient, so they are excluded
-- from turnaround and counted in premade_orders.
select
    s.month,
    s.clinic_id,
    s.clinic_name,
    count(o.order_id) filter (where o.order_timing = 'same_day') as orders_measured,
    count(o.order_id) filter (where o.order_timing = 'pre_made') as premade_orders,
    sum(o.order_to_dispense_minutes) filter (where o.order_timing = 'same_day')
        as total_turnaround_minutes,
    round(avg(o.order_to_dispense_minutes) filter (where o.order_timing = 'same_day'), 1)
        as avg_turnaround_minutes,
    round(median(o.order_to_dispense_minutes) filter (where o.order_timing = 'same_day'), 1)
        as median_turnaround_minutes,
    round(avg(o.order_to_verify_minutes) filter (where o.order_timing = 'same_day'), 1)
        as avg_order_to_verify_minutes,
    round(avg(o.verify_to_dispense_minutes) filter (where o.order_timing = 'same_day'), 1)
        as avg_verify_to_dispense_minutes
from {{ ref('int_month_clinic_spine') }} as s
left join {{ ref('fct_pharmacy_orders') }} as o
    on o.clinic_id = s.clinic_id
    and o.appointment_month = s.month
    and o.order_status = 'dispensed'
group by all
