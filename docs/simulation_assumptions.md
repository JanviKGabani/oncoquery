# Simulation assumptions

**All data is synthetic.** Patients come from Synthea v4.0.0. Clinics, infusion appointments and pharmacy orders are simulated by `oncoquery/simulate.py`. None of it describes a real cancer center.

## Fixed settings
| Setting | Value | Why |
|---|---|---|
| Random seed | 42 | Same seed gives byte-identical output |
| As-of date ("today") | 2026-11-30 | So "last month" always means November 2026 and the eval answers never change |
| Operations window | 2024-12-01 to 2026-11-30 (24 months) | |
| Synthea population | 8,000 living patients aged 40–85, Massachusetts | 2,000 gave only ~3 infusions/day. Older adults raise the cancer rate |

## Oncology cohort
- A patient is in the cohort if their first condition matching *malignant, carcinoma, leukemia, lymphoma, (non-)small cell* or *neoplasm of prostate* started on or before the as-of date, and they were alive on 2024-12-01. *Suspected, benign, in situ* and *history of* conditions don't count.
- The cancer type comes from that first diagnosis: breast, lung, colorectal, prostate, hematologic, head and neck, or other.
- Head-and-neck cancers are the largest group because Synthea v4's dental diagnosis submodules produce many oral cancers. That's a quirk of the generator, not real epidemiology.

## Treatment
- The chance a cohort patient gets infusion therapy depends on cancer type: from 30% for prostate (usually treated with hormones or radiation) to 85% for hematologic.
- The first course starts 10–35 days after diagnosis. Patients diagnosed more than 6 months before the window start a new course at a random point in it. 35% get a second course 5–13 months later.
- Regimens are simplified (for example AC every 21 days, FOLFOX every 14 days, weekly paclitaxel + trastuzumab, weekly cisplatin with radiation). The drug codes are the RxNorm codes Synthea already uses. Ondansetron is ordered with every visit.
- Weekend dates move to Monday. Visits stop at death or the as-of date.

## Clinics
- 6 fictional clinics across 4 sites, open 08:00–17:00 on weekdays.
- Chair counts (1–3) are scaled to the simulated population, so they're far smaller than a real center.
- Scheduling does **not** enforce chair capacity, so visits can occasionally overlap in a 1-chair clinic.
- Each patient has a usual clinic, weighted by cancer type. 8% of visits happen at another clinic.

## Appointment outcomes
- Base rates: completed 86.5%, no-show 5%, cancelled 6%, rescheduled 2.5%.
- No-shows are ×1.5 on Mondays and ×0.4 on cycle 1. Cancellations are ×1.6 in December–February.
- A rescheduled visit creates a new appointment 1–7 business days later, linked by `rescheduled_from_id`.

## Workflow times (completed visits)
- Check-in is the scheduled time + Normal(−8, 9) minutes, clipped to −45…+40.
- Wait (check-in → chair start) is lognormal with a 22-minute median, adjusted:
  - ×1.4 for 10:00–13:00
  - ×1.25 at Main Campus Infusion and ×1.1 at Thoracic & GI
  - +10% per year (a slow upward trend)
- Chair time is the regimen length × Normal(1, 0.12).

## Pharmacy orders
- One order per drug, plus ondansetron, for completed and no-show visits. Cancelled and rescheduled visits are assumed to be stopped before ordering.
- 60% of orders are pre-made the afternoon before (13:00–17:00 on the previous weekday). The rest are placed 10–40 minutes after check-in, once labs are back. Every no-show order is pre-made, so it ends up `cancelled`.
- Order → verification is lognormal with an 18-minute median. Verification → dispense is lognormal with a 35-minute median.

## Data-quality issues injected on purpose
`inject_issues()` damages a copy of the clean tables and logs every changed row ID to `data/_private/injection_log.json`. That file is outside the database and is never shown to the assistant. The issue types are:
1. an undocumented status code
2. missing check-in times
3. check-in after chair start
4. one clinic spelled two ways
5. duplicated pharmacy order rows

Notebook 02 has to find them without looking at the log.
