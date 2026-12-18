-- New oncology patients by month and cancer type: patients whose FIRST-EVER cancer
-- diagnosis falls in the month. Not tied to a clinic (diagnosis happens before infusion).
with months as (
    select distinct month from {{ ref('int_month_clinic_spine') }}
),

types as (
    select distinct cancer_type from {{ ref('dim_oncology_patients') }}
)

select
    m.month,
    t.cancer_type,
    count(p.patient_id) as new_patients
from months as m
cross join types as t
left join {{ ref('dim_oncology_patients') }} as p
    on p.first_cancer_diagnosis_month = m.month and p.cancer_type = t.cancer_type
group by all
