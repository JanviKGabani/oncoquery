# Tableau exports (simulated data)

Flat CSVs for building a Tableau Public dashboard by hand. **All data is synthetic**
(Synthea patients plus simulated clinic operations). No real patient data.

Regenerate: `python scripts/export_tableau.py`

| File | Grain | Use for |
|---|---|---|
| `clinic_month_metrics.csv` | clinic × month | KPI trends: no-show rate, wait, chair utilization, pharmacy turnaround, on-time start |
| `infusion_visits.csv` | one infusion appointment | drill-downs, weekday/hour patterns, wait distribution |
| `pharmacy_orders.csv` | one pharmacy order (deduplicated) | turnaround by step, pre-made vs same-day orders |
| `new_patients_by_month.csv` | month × cancer type | new oncology patient volume |
| `clinics.csv` | clinic | chairs and hours; join key `clinic_id` |
| `readiness_checks.csv` | one data-quality rule | data readiness panel (rows affected, severity) |
| `eval_results.csv` | question × eval run | only written once a real eval run exists |

Notes
- Rates are fractions (0.059 = 5.9%); set number format to percentage in Tableau.
- Metric definitions match `docs/semantic_layer.md`. Use the provided rate columns or
  recompute as SUM(numerator)/SUM(denominator); do not average monthly rates.
- Data covers 2024-12-01 to 2026-11-30.
