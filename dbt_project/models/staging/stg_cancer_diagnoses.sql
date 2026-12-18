-- One row per cancer condition from Synthea conditions.
-- Definition of "cancer" (same rule as the cohort in oncoquery/build_db.py): the
-- description names a malignancy; suspected, benign, in-situ and history-of conditions
-- are excluded. Dates are calendar dates (no time zone issue).
with conditions as (
    select * from {{ source('raw', 'conditions') }}
),

cancer as (
    select
        patient as patient_id,
        code as condition_code,
        description as condition_description,
        start as diagnosis_date,
        stop as resolved_date
    from conditions
    where regexp_matches(
            lower(description),
            'malignant|carcinoma|leukemia|lymphoma|non-small cell|small cell|neoplasm of prostate'
        )
        and not regexp_matches(lower(description), 'suspected|benign|in situ|history of')
)

select
    *,
    case
        when lower(condition_description) like '%breast%' then 'breast'
        when regexp_matches(lower(condition_description), 'lung|small cell') then 'lung'
        when regexp_matches(lower(condition_description), 'colon|rect|colorectal') then 'colorectal'
        when lower(condition_description) like '%prostate%' then 'prostate'
        when regexp_matches(lower(condition_description), 'leukemia|lymphoma|myelo')
            then 'hematologic'
        when regexp_matches(
                lower(condition_description),
                'tongue|tonsil|laryn|mouth|parotid|mandible|head|gum|glott|palate|cheek|pharyn'
                || '|retromolar|sinus|lip|gingiva|salivary|nasal|skull'
            ) then 'head_and_neck'
        else 'other'
    end as cancer_type
from cancer
