-- Chair utilization by clinic and month.
-- occupied = minutes between chair start and chair end on completed visits, clipped to
-- clinic open hours (08:00-17:00); time after close is not counted.
-- available = chairs_available x open minutes per day x weekdays in the month.
with occupied as (
    select
        clinic_id,
        appointment_month as month,
        greatest(
            0,
            date_diff(
                'minute',
                greatest(chair_start_time, appointment_date + interval {{ var('clinic_open_hour') }} hour),
                least(chair_end_time, appointment_date + interval {{ var('clinic_close_hour') }} hour)
            )
        ) as minutes
    from {{ ref('fct_infusion_visits') }}
    where is_completed
),

totals as (
    select
        s.month,
        s.clinic_id,
        s.clinic_name,
        s.chairs_available,
        s.weekdays,
        s.chairs_available * s.open_minutes_per_day * s.weekdays as available_chair_minutes,
        coalesce(sum(o.minutes), 0) as occupied_chair_minutes
    from {{ ref('int_month_clinic_spine') }} as s
    left join occupied as o on o.clinic_id = s.clinic_id and o.month = s.month
    group by 1, 2, 3, 4, 5, 6
)

select
    *,
    round(occupied_chair_minutes / available_chair_minutes, 4) as chair_utilization
from totals
