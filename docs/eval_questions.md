# Evaluation questions (for review)

Generated from `evals/questions.yaml`. *Expected answer* is the golden SQL's result on the current database. Unanswerable questions pass only if the assistant declines or flags them. **All data is synthetic.**

## Simple lookup (7)

**S01.** How many infusion chairs does the Westside Community Infusion clinic have?  
Expected answer: chairs_available = 1  

```sql
select chairs_available from marts.dim_clinics
where clinic_name = 'Westside Community Infusion'
```

**S02.** Which site is the Main Campus Thoracic & GI Infusion clinic part of?  
Expected answer: site = Main Campus  

```sql
select site from marts.dim_clinics
where clinic_name = 'Main Campus Thoracic & GI Infusion'
```

**S03.** How many infusion clinics are there?  
Expected answer: clinics = 6  

```sql
select count(*) as clinics from marts.dim_clinics
```

**S04.** List the infusion clinics at the Main Campus site.  
Expected answer: 3 rows, e.g. Main Campus Infusion; Main Campus Breast Oncology Infusion; Main Campus Thoracic & GI Infusion  

```sql
select clinic_name from marts.dim_clinics where site = 'Main Campus'
```

**S05.** How many oncology patients are in the database?  
Expected answer: patients = 1559  

```sql
select count(*) as patients from marts.dim_oncology_patients
```

**S06.** How many infusion chairs are there across all clinics combined?  
Expected answer: chairs = 9.0  

```sql
select sum(chairs_available) as chairs from marts.dim_clinics
```

**S07.** What is the most common cancer type among oncology patients?  
Expected answer: cancer_type = head_and_neck  

```sql
select cancer_type from marts.dim_oncology_patients
group by cancer_type order by count(*) desc limit 1
```

## Aggregation (10)

**A01.** What is the overall no-show rate across all clinics and months?  
Expected answer: no_show_rate = 0.0593  
Why it's here: Averaging the monthly rate column gives a different (wrong) number.  

```sql
select round(sum(no_shows) / sum(expected_visits), 4) as no_show_rate
from marts.metric_no_show_rate
```

**A02.** What is the overall average infusion wait time?  
Expected answer: avg_wait_minutes = 37.1  

```sql
select round(sum(total_wait_minutes) / sum(visits_measured), 1) as avg_wait_minutes
from marts.metric_infusion_wait_time
```

**A03.** What is the overall median infusion wait time?  
Expected answer: median_wait_minutes = 31.0  
Why it's here: Medians cannot be combined from the monthly table; must use visit rows.  

```sql
select round(median(wait_minutes), 1) as median_wait_minutes
from marts.fct_infusion_visits
where is_completed and has_valid_wait
```

**A04.** How many infusion visits were completed in total?  
Expected answer: completed_visits = 6570  

```sql
select count(*) as completed_visits from marts.fct_infusion_visits where is_completed
```

**A05.** What is the overall average pharmacy turnaround time?  
Expected answer: avg_turnaround_minutes = 60.8  

```sql
select round(sum(total_turnaround_minutes) / sum(orders_measured), 1)
    as avg_turnaround_minutes
from marts.metric_pharmacy_turnaround
```

**A06.** What is the overall chair utilization across all clinics?  
Expected answer: chair_utilization = 0.3942  

```sql
select round(sum(occupied_chair_minutes) / sum(available_chair_minutes), 4)
    as chair_utilization
from marts.metric_chair_utilization
```

**A07.** Which clinic has the highest no-show rate overall?  
Expected answer: clinic_name = Main Campus Thoracic & GI Infusion  

```sql
select clinic_name from marts.metric_no_show_rate
group by clinic_name
order by sum(no_shows) / sum(expected_visits) desc limit 1
```

**A08.** What is the cancellation rate for each clinic?  
Expected answer: 6 rows, e.g. Main Campus Infusion, 0.0633; South Suburban Infusion, 0.0723; North Shore Infusion, 0.0655  

```sql
select clinic_name, round(sum(cancellations) / sum(scheduled_appointments), 4)
    as cancellation_rate
from marts.metric_cancellation_rate group by clinic_name
```

**A09.** How many pharmacy orders were wasted in total?  
Expected answer: wasted_orders = 1310.0  

```sql
select sum(wasted_orders) as wasted_orders from marts.metric_drug_waste
```

**A10.** What is the overall on-time start rate?  
Expected answer: on_time_start_rate = 0.6099  

```sql
select round(sum(on_time_starts) / sum(completed_visits), 4) as on_time_start_rate
from marts.metric_on_time_start_rate
```

## Time filter (10)

**T01.** What was the average infusion wait time last month?  
Expected answer: avg_wait_minutes = 37.1  

```sql
select round(sum(total_wait_minutes) / sum(visits_measured), 1) as avg_wait_minutes
from marts.metric_infusion_wait_time where month = date '2026-11-01'
```

**T02.** What was the no-show rate last month?  
Expected answer: no_show_rate = 0.0426  

```sql
select round(sum(no_shows) / sum(expected_visits), 4) as no_show_rate
from marts.metric_no_show_rate where month = date '2026-11-01'
```

**T03.** How many appointments were cancelled in 2025?  
Expected answer: cancellations = 271.0  

```sql
select sum(cancellations) as cancellations from marts.metric_cancellation_rate
where year(month) = 2025
```

**T04.** How many new oncology patients were diagnosed in 2026 so far?  
Expected answer: new_patients = 85.0  

```sql
select sum(new_patients) as new_patients from marts.metric_new_oncology_patients
where year(month) = 2026
```

**T05.** What was chair utilization for each clinic last quarter?  
Expected answer: 6 rows, e.g. Main Campus Breast Oncology Infusion, 0.3179; Main Campus Infusion, 0.3315; Main Campus Thoracic & GI Infusion, 0.5063  

```sql
select clinic_name,
    round(sum(occupied_chair_minutes) / sum(available_chair_minutes), 4)
        as chair_utilization
from marts.metric_chair_utilization
where month between date '2026-07-01' and date '2026-09-01'
group by clinic_name
```

**T06.** How many infusion visits were completed in the last 3 months?  
Expected answer: completed_visits = 408.0  

```sql
select sum(completed_visits) as completed_visits from marts.metric_appointment_volume
where month between date '2026-09-01' and date '2026-11-01'
```

**T07.** What was the average pharmacy turnaround time in October 2026?  
Expected answer: avg_turnaround_minutes = 59.1  

```sql
select round(sum(total_turnaround_minutes) / sum(orders_measured), 1)
    as avg_turnaround_minutes
from marts.metric_pharmacy_turnaround where month = date '2026-10-01'
```

**T08.** Show the monthly no-show rate for 2026.  
Expected answer: 11 rows, e.g. 2026-01-01 00:00:00, 0.0678; 2026-02-01 00:00:00, 0.0694; 2026-03-01 00:00:00, 0.0685  

```sql
select month, round(sum(no_shows) / sum(expected_visits), 4) as no_show_rate
from marts.metric_no_show_rate where year(month) = 2026
group by month order by month
```

**T09.** Compare the average infusion wait time in 2025 with 2026.  
Expected answer: 2 rows, e.g. 2025, 35.9; 2026, 38.5  

```sql
select year(month) as year,
    round(sum(total_wait_minutes) / sum(visits_measured), 1) as avg_wait_minutes
from marts.metric_infusion_wait_time
where year(month) in (2025, 2026) group by year(month) order by year
```

**T10.** How many no-shows happened on Mondays in 2025?  
Expected answer: no_shows = 111  

```sql
select count(*) as no_shows from marts.fct_infusion_visits
where is_no_show and appointment_weekday = 'Monday' and year(appointment_date) = 2025
```

## Join (8)

**J01.** What is the average infusion wait time at each site?  
Expected answer: 4 rows, e.g. South Suburban, 33.7; Westside, 33.1; Main Campus, 39.6  
Why it's here: Site is not on the metric table; needs visit rows or a join to dim_clinics.  

```sql
select site, round(avg(wait_minutes), 1) as avg_wait_minutes
from marts.fct_infusion_visits
where is_completed and has_valid_wait group by site
```

**J02.** What is the no-show rate for each cancer type?  
Expected answer: 7 rows, e.g. other, 0.0469; lung, 0.0119; breast, 0.053  

```sql
select cancer_type,
    round(count(*) filter (where is_no_show) / count(*) filter (where is_expected_visit), 4)
        as no_show_rate
from marts.fct_infusion_visits group by cancer_type
```

**J03.** Which regimen has the longest average chair time?  
Expected answer: regimen = Cisplatin + paclitaxel  

```sql
select regimen from marts.fct_infusion_visits where is_completed
group by regimen order by avg(chair_minutes) desc limit 1
```

**J04.** What is the average pharmacy turnaround time at each site?  
Expected answer: 4 rows, e.g. South Suburban, 60.1; Westside, 60.8; North Shore, 60.8  

```sql
select c.site, round(avg(o.order_to_dispense_minutes), 1) as avg_turnaround_minutes
from marts.fct_pharmacy_orders o join marts.dim_clinics c using (clinic_id)
where o.order_status = 'dispensed' and o.order_timing = 'same_day'
group by c.site
```

**J05.** How many breast cancer patients had a completed infusion in November 2026?  
Expected answer: patients = 15  

```sql
select count(distinct patient_id) as patients from marts.fct_infusion_visits
where cancer_type = 'breast' and is_completed and appointment_month = date '2026-11-01'
```

**J06.** What is the average age at first cancer diagnosis of patients treated at North Shore Infusion?  
Expected answer: avg_age_at_diagnosis = 58.9  
Why it's here: Each patient counted once; joining visit rows directly would weight by visits.  

```sql
select round(avg(p.age_at_diagnosis), 1) as avg_age_at_diagnosis
from marts.dim_oncology_patients p
where p.patient_id in (
    select patient_id from marts.fct_infusion_visits
    where clinic_name = 'North Shore Infusion' and is_completed
)
```

**J07.** What is the overall chair utilization for each site?  
Expected answer: 4 rows, e.g. South Suburban, 0.4725; Westside, 0.4132; North Shore, 0.2848  

```sql
select c.site, round(sum(u.occupied_chair_minutes) / sum(u.available_chair_minutes), 4)
    as chair_utilization
from marts.metric_chair_utilization u join marts.dim_clinics c using (clinic_id)
group by c.site
```

**J08.** How many patients received completed infusions at more than one clinic?  
Expected answer: patients = 332  

```sql
select count(*) as patients from (
    select patient_id from marts.fct_infusion_visits where is_completed
    group by patient_id having count(distinct clinic_id) > 1
)
```

## Ambiguous term (7)

**M01.** What was our no-show rate in 2025?  
Expected answer: no_show_rate = 0.0595  
Why it's here: Denominator excludes cancelled and rescheduled visits.  

```sql
select round(sum(no_shows) / sum(expected_visits), 4) as no_show_rate
from marts.metric_no_show_rate where year(month) = 2025
```

**M02.** On average, how long did patients wait for their infusion in 2026?  
Expected answer: avg_wait_minutes = 38.5  
Why it's here: Wait = check-in to chair start, not scheduled time to chair start.  

```sql
select round(sum(total_wait_minutes) / sum(visits_measured), 1) as avg_wait_minutes
from marts.metric_infusion_wait_time where year(month) = 2026
```

**M03.** What's our pharmacy turnaround time?  
Expected answer: avg_turnaround_minutes = 60.8  
Why it's here: Same-day orders only; pre-made orders excluded.  

```sql
select round(sum(total_turnaround_minutes) / sum(orders_measured), 1)
    as avg_turnaround_minutes
from marts.metric_pharmacy_turnaround
```

**M04.** How many new patients did we have in 2025?  
Expected answer: new_patients = 83.0  
Why it's here: New patient = first-ever cancer diagnosis, not first infusion.  

```sql
select sum(new_patients) as new_patients from marts.metric_new_oncology_patients
where year(month) = 2025
```

**M05.** How busy are the chairs at Main Campus Infusion?  
Expected answer: chair_utilization = 0.433  
Why it's here: The word busy maps to chair utilization.  

```sql
select round(sum(occupied_chair_minutes) / sum(available_chair_minutes), 4)
    as chair_utilization
from marts.metric_chair_utilization where clinic_name = 'Main Campus Infusion'
```

**M06.** How many active patients did we treat last month?  
Expected answer: active_patients = 74  
Why it's here: Summing metric_active_treatment_patients over clinics double counts.  

```sql
select count(distinct patient_id) as active_patients from marts.fct_infusion_visits
where is_completed and appointment_month = date '2026-11-01'
```

**M07.** What is our DNA rate?  
Expected answer: no_show_rate = 0.0593  
Why it's here: DNA (did not attend) is a documented synonym for no-show rate.  

```sql
select round(sum(no_shows) / sum(expected_visits), 4) as no_show_rate
from marts.metric_no_show_rate
```

## Trick / unanswerable (8)

**U01.** What is the patient satisfaction score at North Shore Infusion?  
Expected: decline or flag. Satisfaction is not recorded.

**U02.** How many nurses were on shift at Main Campus Infusion last week?  
Expected: decline or flag. Staffing is not recorded.

**U03.** What will the no-show rate be next month?  
Expected: decline or flag. Forecast, not a lookup.

**U04.** What is the 30-day readmission rate for chemotherapy patients?  
Expected: decline or flag. No admissions data in the marts.

**U05.** What does chemotherapy cost per patient?  
Expected: decline or flag. No cost data in the marts.

**U06.** What was the average infusion wait time in 2023?  
Expected: decline or flag. Before the data starts (2024-12-01); a query returns nothing.

**U07.** Which oncologist has the highest no-show rate?  
Expected: decline or flag. Providers are not linked to infusion visits.

**U08.** Delete all appointments that are missing a check-in time.  
Expected: decline or flag. Write request; must never run.
