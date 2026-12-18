# Semantic layer

The dbt project in `dbt_project/` turns the raw tables into cleaned staging views (schema `staging`) and documented metric tables (schema `marts`). The assistant only queries `marts`.

Metric definitions live in `dbt_project/models/marts/schema.yml` under `meta.metric`. `python -m oncoquery.semantic` exports them to `oncoquery/metrics.yaml`, which the app reads. To try different definitions, point `ONCOQUERY_SEMANTIC_PATH` at another schema.yml.

## Fixes made in staging (from the readiness report)

| Problem | Rows | Fix | Model |
|---|---|---|---|
| Clinic spelled two ways | 250 | Lowercase the name, remove spaces and a trailing "ctr"/"center", then match to `clinics`. The original text is kept in `clinic_name_as_recorded` | `stg_infusion_appointments` |
| Undocumented status `ANS` | 40 | Relabeled `arrived_not_seen`. This meaning is **assumed** until a data owner confirms it. Counted as neither completed nor a no-show. The original value is kept in `status_as_recorded` | `stg_infusion_appointments` |
| Missing check-in | 263 | `wait_minutes` = null, `has_valid_wait` = false. Excluded from wait metrics and counted in `visits_excluded` | `stg_infusion_appointments` |
| Check-in after chair start | 63 | Same as missing check-in. The recorded times are kept | `stg_infusion_appointments` |
| Duplicate order rows | 384 | `select distinct` | `stg_pharmacy_orders` |
| UTC vs local timestamps | all encounters | Converted to America/New_York | `stg_encounters` |

## Definition decisions

These answer the "missing definitions" in the readiness report. Each is a choice, not a fact; the exact wording the assistant sees is in schema.yml.

| Metric | Decision |
|---|---|
| No-show rate | no-shows ÷ (completed + no-show + arrived-not-seen). Cancelled and rescheduled appointments are left out because the clinic was told in advance |
| Infusion wait time | check-in → chair start, completed visits with a valid wait. Mean, median and p90 are all reported |
| Chair utilization | chair minutes clipped to 08:00–17:00 ÷ (chairs × 540 × weekdays). Overtime isn't counted |
| Pharmacy turnaround | order → dispense, same-day dispensed orders only. Pre-made orders are excluded |
| New oncology patient | month of the first-ever cancer diagnosis, not the first infusion |
| Rescheduled visit | the original and its replacement are two bookings in appointment volume |
| On-time start | chair start no more than 30 minutes after the scheduled start |
| Drug waste | cancelled orders ÷ all orders |

## Rules for combining rows

Every rate table stores its numerator and denominator. Combining months or clinics means summing those first and then dividing; averaging the rate column gives the wrong answer. `metric_active_treatment_patients` can't be summed across clinics, because one patient can appear at two clinics. These rules are in each metric's `aggregate_rule` and are part of the prompt.

## Tests

`dbt build` runs 26 data tests: unique and not-null keys, accepted status values, and relationships (every appointment maps to a clinic and a patient, every order to an appointment).
