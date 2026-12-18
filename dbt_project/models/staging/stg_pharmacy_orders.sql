-- One row per pharmacy order, cleaned.
-- Fix: the feed contains exact duplicate rows (same order_id, same values). Keep one copy.
-- `order_timing` separates same-day orders (placed on the visit day, after check-in) from
-- pre-made orders (placed on an earlier day); turnaround metrics treat them differently.
with deduped as (
    select distinct * from {{ source('raw', 'pharmacy_orders') }}
)

select
    o.order_id,
    o.appointment_id,
    o.patient_id,
    a.clinic_id,
    cast(o.medication_code as varchar) as medication_code,
    o.medication_description,
    o.order_time,
    o.verified_time,
    o.dispensed_time,
    o.order_status,
    case
        when cast(o.order_time as date) < a.appointment_date then 'pre_made'
        else 'same_day'
    end as order_timing,
    a.appointment_date,
    a.appointment_month,
    date_diff('minute', o.order_time, o.verified_time) as order_to_verify_minutes,
    date_diff('minute', o.verified_time, o.dispensed_time) as verify_to_dispense_minutes,
    date_diff('minute', o.order_time, o.dispensed_time) as order_to_dispense_minutes
from deduped as o
left join {{ ref('stg_infusion_appointments') }} as a using (appointment_id)
