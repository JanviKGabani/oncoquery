-- Patients in active infusion treatment by clinic and month: distinct patients with at
-- least one completed infusion visit at that clinic in the month. A patient treated at two
-- clinics counts once per clinic, so do not sum clinics to get a total; use
-- fct_infusion_visits with count(distinct patient_id) instead.
select
    s.month,
    s.clinic_id,
    s.clinic_name,
    count(distinct v.patient_id) as active_patients
from {{ ref('int_month_clinic_spine') }} as s
left join {{ ref('fct_infusion_visits') }} as v
    on v.clinic_id = s.clinic_id and v.appointment_month = s.month and v.is_completed
group by all
