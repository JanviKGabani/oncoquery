-- One row per patient with at least one cancer diagnosis on or before the as-of date.
-- first_cancer_* come from the earliest cancer diagnosis (ties broken by description).
with ranked as (
    select
        *,
        row_number() over (
            partition by patient_id order by diagnosis_date, condition_description
        ) as rn
    from {{ ref('stg_cancer_diagnoses') }}
    where diagnosis_date <= date '{{ var("as_of_date") }}'
)

select
    p.patient_id,
    p.birth_date,
    p.death_date,
    p.gender,
    p.race,
    p.ethnicity,
    r.diagnosis_date as first_cancer_diagnosis_date,
    cast(date_trunc('month', r.diagnosis_date) as date) as first_cancer_diagnosis_month,
    r.condition_description as first_cancer_description,
    r.cancer_type,
    date_diff('year', p.birth_date, r.diagnosis_date) as age_at_diagnosis
from ranked as r
join {{ ref('stg_patients') }} as p using (patient_id)
where r.rn = 1
