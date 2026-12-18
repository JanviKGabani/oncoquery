# User guide

*For clinic and operations managers. All data in OncoQuery is synthetic.*

## What it does

You type a question about infusion operations in plain English. OncoQuery looks it up in the clinic data and gives you:

- a short answer with the number and the time period
- the **definition** it used (for example, how a "no-show" is counted)
- the **SQL** it ran, so an analyst can check it
- the result table

If it isn't sure, it says **Needs review** and tells you why, instead of giving you a confident answer.

## Good questions to ask

| You want to know | Ask |
|---|---|
| Missed appointments | "What was the no-show rate last month?" |
| Waiting | "What was the average infusion wait time at each site?" |
| Capacity | "What was chair utilization for each clinic last quarter?" |
| Pharmacy | "What was the average pharmacy turnaround time in October 2026?" |
| Volume | "How many infusion visits were completed in the last 3 months?" |
| New patients | "How many new oncology patients were diagnosed in 2026 so far?" |

Tips:
- Name the time period. "Last month" means November 2026, because the data runs through 2026-11-30.
- Name the clinic or site if you only want one: Main Campus, North Shore, Westside or South Suburban.
- Ask one thing at a time.

## What the words mean

These definitions are the ones the assistant uses. The full list is under **Show definition used** on any answer.

- **No-show rate**: patients who didn't come and didn't cancel ÷ visits that were expected that day. Cancelled and rescheduled visits are left out because the clinic knew in advance.
- **Infusion wait time**: minutes from check-in to sitting in the infusion chair. It is *not* measured from the scheduled time.
- **Chair utilization**: chair time used during open hours (8am–5pm on weekdays) ÷ chair time available.
- **Pharmacy turnaround**: minutes from drug order to dispense, for orders placed on the day of the visit. Orders prepared the day before are left out.
- **New oncology patient**: someone whose first cancer diagnosis falls in that month.

## When you see "Needs review"

The answer may still be right, but check it before you use it. These are the reasons you'll see:

| Reason | What to do |
|---|---|
| The first query failed and was corrected | Look at the SQL, or ask an analyst |
| The question uses a term with no definition | Rephrase using one of the terms above, or ask the data team to define it |
| The query combined many tables | Ask an analyst to check the joins |
| The query returned no data | Check the date range: the data covers December 2024 to November 2026 |

## What it can't answer

OncoQuery only knows infusion appointments, pharmacy orders, clinics and diagnoses. It will tell you it can't answer questions about patient satisfaction, staffing, costs, readmissions, individual doctors, or the future. It never changes data.

## Limits in the public demo

When live AI answers are off, the example questions show a **reference answer**: the hand-checked SQL from the test set, run on the data, labeled as not written by the AI. When live answers are on, questions are limited to 10 per visit, and repeated questions are answered from a cache.
