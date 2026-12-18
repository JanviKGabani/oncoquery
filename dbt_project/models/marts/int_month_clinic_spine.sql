-- Every clinic x month in the reporting window, with the number of weekdays (clinic
-- open days) in the month. Used so months with zero activity still appear.
{{ config(schema='staging') }}
with days as (
    select cast(d as date) as day
    from range(
        date '{{ var("window_start") }}',
        date '{{ var("as_of_date") }}' + interval 1 day,
        interval 1 day
    ) as t(d)
),

months as (
    select
        cast(date_trunc('month', day) as date) as month,
        count(*) filter (where dayofweek(day) between 1 and 5) as weekdays
    from days
    group by 1
)

select m.month, m.weekdays, c.clinic_id, c.clinic_name, c.site, c.chairs_available,
    c.open_minutes_per_day
from months as m
cross join {{ ref('stg_clinics') }} as c
