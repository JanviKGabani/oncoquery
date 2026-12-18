"""Simulated cancer-center operations layer built on top of Synthea patients.

Synthea gives realistic patients and diagnoses, but no scheduling or pharmacy workflow.
This module simulates three operational tables for the oncology cohort:

- clinics: infusion clinics, their site and chair count
- infusion_appointments: one row per scheduled infusion visit with workflow timestamps
- pharmacy_orders: one row per drug order tied to an infusion appointment

Every number below is an assumption, not a fact about any real cancer center. The
assumptions are listed here (and in docs/simulation_assumptions.md) so they can be
challenged. After the clean tables are built, `inject_issues` deliberately damages a
copy of them and records exactly what it changed in a private log.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from oncoquery import config

logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------------------
# Assumptions
# --------------------------------------------------------------------------------------

# Clinics are fictional. Chair counts are scaled to a ~2,000-person simulated population,
# so they are much smaller than a real infusion center. Scheduling does not enforce
# chair capacity, so a 1-chair clinic can occasionally show overlapping visits.
CLINICS = pd.DataFrame(
    [
        ("CL01", "Main Campus Infusion", "Main Campus", 3),
        ("CL02", "Main Campus Breast Oncology Infusion", "Main Campus", 1),
        ("CL03", "Main Campus Thoracic & GI Infusion", "Main Campus", 1),
        ("CL04", "North Shore Infusion", "North Shore", 2),
        ("CL05", "Westside Community Infusion", "Westside", 1),
        ("CL06", "South Suburban Infusion", "South Suburban", 1),
    ],
    columns=["clinic_id", "clinic_name", "site", "chairs_available"],
)
CLINIC_OPEN_HOUR = 8  # 08:00
CLINIC_CLOSE_HOUR = 17  # 17:00, so 9 chair-hours per chair per weekday

# Which clinic a patient is usually treated at, by cancer type (probabilities by clinic).
HOME_CLINIC_WEIGHTS: dict[str, list[float]] = {
    #               CL01  CL02  CL03  CL04  CL05  CL06
    "breast": [0.15, 0.50, 0.00, 0.15, 0.10, 0.10],
    "lung": [0.20, 0.00, 0.45, 0.15, 0.10, 0.10],
    "colorectal": [0.20, 0.00, 0.45, 0.15, 0.10, 0.10],
    "prostate": [0.50, 0.00, 0.00, 0.20, 0.15, 0.15],
    "hematologic": [0.70, 0.00, 0.00, 0.10, 0.10, 0.10],
    "head_and_neck": [0.55, 0.00, 0.00, 0.15, 0.15, 0.15],
    "other": [0.55, 0.00, 0.00, 0.15, 0.15, 0.15],
}
AWAY_CLINIC_PROB = 0.08  # share of visits at a clinic other than the patient's usual one


@dataclass(frozen=True)
class Regimen:
    """A simplified chemotherapy regimen: what is infused, how often, and for how long."""

    name: str
    drugs: tuple[str, ...]  # RxNorm codes, taken from Synthea's own medication list
    cycle_days: int
    min_cycles: int
    max_cycles: int
    chair_minutes: int


# RxNorm codes as they appear in Synthea's medications.csv.
DRUGS: dict[str, str] = {
    "1740467": "2 ML Ondansetron 2 MG/ML Injection",
    "583214": "Paclitaxel 100 MG Injection",
    "1803932": "Leucovorin 100 MG Injection",
    "1736776": "10 ML oxaliplatin 5 MG/ML Injection",
    "1657066": "4 ML bevacizumab 25 MG/ML Injection",
    "1736854": "Cisplatin 50 MG Injection",
    "226719": "etoposide 100 MG Injection [Etopophos]",
    "1860480": "1 ML DOCEtaxel 20 MG/ML Injection",
    "1790099": "10 ML Doxorubicin Hydrochloride 2 MG/ML Injection",
    "1734919": "Cyclophosphamide 1000 MG Injection",
    "2119714": "5 ML hyaluronidase-oysk 2000 UNT/ML / trastuzumab-oysk 120 MG/ML Injection",
    "1791701": "10 ML Fluorouracil 50 MG/ML Injection",
}
ANTIEMETIC = "1740467"  # ondansetron is ordered with every chemo visit

REGIMENS: dict[str, list[Regimen]] = {
    "breast": [
        Regimen("AC", ("1790099", "1734919"), 21, 4, 4, 120),
        Regimen("Weekly paclitaxel + trastuzumab", ("583214", "2119714"), 7, 8, 12, 150),
    ],
    "lung": [
        Regimen("Cisplatin + paclitaxel", ("1736854", "583214"), 21, 4, 6, 240),
        Regimen("Cisplatin + etoposide", ("1736854", "226719"), 21, 4, 6, 210),
        Regimen("Bevacizumab maintenance", ("1657066",), 21, 4, 10, 90),
    ],
    "colorectal": [
        Regimen("FOLFOX", ("1736776", "1803932", "1791701"), 14, 6, 12, 180),
        Regimen(
            "FOLFOX + bevacizumab", ("1736776", "1803932", "1791701", "1657066"), 14, 6, 12, 210
        ),
    ],
    "prostate": [Regimen("Docetaxel", ("1860480",), 21, 4, 8, 90)],
    "hematologic": [
        Regimen("Cyclophosphamide + doxorubicin", ("1734919", "1790099"), 21, 4, 6, 150)
    ],
    "head_and_neck": [
        Regimen("Weekly cisplatin with radiation", ("1736854",), 7, 6, 7, 120),
        Regimen("Cisplatin", ("1736854",), 21, 3, 6, 180),
    ],
    "other": [Regimen("Cisplatin", ("1736854",), 21, 3, 6, 180)],
}

# Probability that a cohort patient gets a course of infusion therapy.
# Prostate cancer is mostly treated without infusions (hormone therapy, radiation).
TREATMENT_PROB = {
    "breast": 0.75,
    "lung": 0.80,
    "colorectal": 0.75,
    "prostate": 0.30,
    "hematologic": 0.85,
    "head_and_neck": 0.65,
    "other": 0.55,
}
SECOND_COURSE_PROB = 0.35  # a second line / maintenance course later in the window

# Appointment outcomes (base rates before adjustments).
STATUS_BASE = {"completed": 0.865, "no_show": 0.05, "cancelled": 0.06, "rescheduled": 0.025}
MONDAY_NO_SHOW_MULTIPLIER = 1.5  # weekend-to-Monday transport/no-call problems
WINTER_CANCEL_MULTIPLIER = 1.6  # Dec-Feb weather cancellations
FIRST_VISIT_NO_SHOW_MULTIPLIER = 0.4  # patients rarely miss their first chemo visit

# Workflow timing (minutes).
ARRIVAL_OFFSET_MEAN = -8  # patients tend to arrive a few minutes early
ARRIVAL_OFFSET_SD = 9
WAIT_MEDIAN = 22  # check-in to chair start
MIDDAY_WAIT_MULTIPLIER = 1.4  # 10:00-13:00 is the busiest block
BUSY_CLINIC_WAIT_MULTIPLIER = {"CL01": 1.25, "CL03": 1.1}
WAIT_TREND_PER_YEAR = 0.10  # waits creep up ~10%/year (gives a real trend to find)
VERIFY_MEDIAN = 18  # pharmacy order to pharmacist verification
DISPENSE_MEDIAN = 35  # verification to dispense (compounding)
PREMADE_ORDER_PROB = 0.6  # orders placed the afternoon before; the rest after day-of labs


# --------------------------------------------------------------------------------------
# Cohort helpers
# --------------------------------------------------------------------------------------


def classify_cancer(description: str) -> str:
    """Map a Synthea condition description to a coarse cancer type."""
    text = description.lower()
    if "breast" in text:
        return "breast"
    if "lung" in text or "small cell" in text:
        return "lung"
    if "colon" in text or "rect" in text or "colorectal" in text:
        return "colorectal"
    if "prostate" in text:
        return "prostate"
    if "leukemia" in text or "lymphoma" in text or "myelo" in text:
        return "hematologic"
    head_neck = (
        "tongue",
        "tonsil",
        "laryn",
        "mouth",
        "parotid",
        "mandible",
        "head",
        "gum",
        "glott",
        "palate",
        "cheek",
        "pharyn",
        "retromolar",
        "sinus",
        "lip",
        "gingiva",
        "salivary",
        "nasal",
        "skull",
    )
    if any(term in text for term in head_neck):
        return "head_and_neck"
    return "other"


def _next_weekday(d: date) -> date:
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _previous_weekday(d: date) -> date:
    d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def _add_business_days(d: date, n: int) -> date:
    for _ in range(n):
        d = _next_weekday(d + timedelta(days=1))
    return d


# --------------------------------------------------------------------------------------
# Clean simulation
# --------------------------------------------------------------------------------------


def _plan_visits(cohort: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """Turn the cohort into a list of planned infusion visits (date, regimen, clinic)."""
    start, end = config.OPS_WINDOW_START, config.AS_OF_DATE
    rows: list[dict] = []
    for p in cohort.itertuples(index=False):
        if rng.random() > TREATMENT_PROB[p.cancer_type]:
            continue
        death = p.death_date if pd.notna(p.death_date) else None
        home = rng.choice(CLINICS["clinic_id"], p=HOME_CLINIC_WEIGHTS[p.cancer_type])

        # First course starts 10-35 days after diagnosis. Patients diagnosed before the
        # window are assumed to start a new line of therapy at a random point in it.
        dx = p.diagnosis_date
        if dx >= start - timedelta(days=180):
            course_starts = [dx + timedelta(days=int(rng.integers(10, 36)))]
        else:
            course_starts = [start + timedelta(days=int(rng.integers(0, 600)))]
        if rng.random() < SECOND_COURSE_PROB:
            course_starts.append(course_starts[0] + timedelta(days=int(rng.integers(150, 400))))

        for course_no, course_start in enumerate(course_starts, start=1):
            regimen = REGIMENS[p.cancer_type][int(rng.integers(len(REGIMENS[p.cancer_type])))]
            n_cycles = int(rng.integers(regimen.min_cycles, regimen.max_cycles + 1))
            for cycle in range(n_cycles):
                visit = _next_weekday(course_start + timedelta(days=cycle * regimen.cycle_days))
                if visit > end or (death and visit >= death):
                    break
                if visit < start:
                    continue
                clinic = home
                if rng.random() < AWAY_CLINIC_PROB:
                    clinic = rng.choice(CLINICS["clinic_id"])
                rows.append(
                    {
                        "patient_id": p.patient_id,
                        "cancer_type": p.cancer_type,
                        "visit_date": visit,
                        "clinic_id": clinic,
                        "regimen": regimen.name,
                        "drugs": regimen.drugs,
                        "chair_minutes": regimen.chair_minutes,
                        "course_number": course_no,
                        "cycle_number": cycle + 1,
                    }
                )
    return pd.DataFrame(rows)


def _draw_status(visit_date: date, cycle_number: int, rng: np.random.Generator) -> str:
    probs = dict(STATUS_BASE)
    if visit_date.weekday() == 0:
        probs["no_show"] *= MONDAY_NO_SHOW_MULTIPLIER
    if cycle_number == 1:
        probs["no_show"] *= FIRST_VISIT_NO_SHOW_MULTIPLIER
    if visit_date.month in (12, 1, 2):
        probs["cancelled"] *= WINTER_CANCEL_MULTIPLIER
    probs["completed"] = 1 - (probs["no_show"] + probs["cancelled"] + probs["rescheduled"])
    return str(rng.choice(list(probs), p=list(probs.values())))


def _scheduled_time(visit_date: date, chair_minutes: int, rng: np.random.Generator) -> datetime:
    """Pick a 30-minute slot; long regimens are booked earlier so they end before close."""
    latest_start = CLINIC_CLOSE_HOUR * 60 - chair_minutes - 30
    slots = np.arange(CLINIC_OPEN_HOUR * 60 + 30, latest_start + 1, 30)
    weights = np.linspace(1.6, 0.6, len(slots))  # mornings are busier
    minute = int(rng.choice(slots, p=weights / weights.sum()))
    return datetime.combine(visit_date, datetime.min.time()) + timedelta(minutes=minute)


def _lognormal_minutes(median: float, sigma: float, rng: np.random.Generator) -> float:
    return float(median * np.exp(rng.normal(0, sigma)))


def build_appointments(cohort: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """Simulate infusion appointments with workflow timestamps (clean, before injection)."""
    visits = _plan_visits(cohort, rng)
    clinic_names = CLINICS.set_index("clinic_id")["clinic_name"]
    records: list[dict] = []

    def add(visit: pd.Series, when: date, status: str, original_key: int | None) -> int:
        scheduled = _scheduled_time(when, visit["chair_minutes"], rng)
        rec = {
            "key": len(records),
            "patient_id": visit["patient_id"],
            "clinic_name": clinic_names[visit["clinic_id"]],
            "clinic_id": visit["clinic_id"],
            "cancer_type": visit["cancer_type"],
            "regimen": visit["regimen"],
            "drugs": visit["drugs"],
            "course_number": visit["course_number"],
            "cycle_number": visit["cycle_number"],
            "scheduled_start": scheduled,
            "check_in_time": pd.NaT,
            "chair_start_time": pd.NaT,
            "chair_end_time": pd.NaT,
            "status": status,
            "original_key": original_key,
        }
        if status == "completed":
            years_in = (when - config.OPS_WINDOW_START).days / 365.25
            offset = float(np.clip(rng.normal(ARRIVAL_OFFSET_MEAN, ARRIVAL_OFFSET_SD), -45, 40))
            check_in = scheduled + timedelta(minutes=offset)
            wait_median = WAIT_MEDIAN * (1 + WAIT_TREND_PER_YEAR * years_in)
            wait_median *= BUSY_CLINIC_WAIT_MULTIPLIER.get(visit["clinic_id"], 1.0)
            if 10 <= scheduled.hour < 13:
                wait_median *= MIDDAY_WAIT_MULTIPLIER
            wait = _lognormal_minutes(wait_median, 0.55, rng)
            chair_start = check_in + timedelta(minutes=wait)
            duration = visit["chair_minutes"] * float(np.clip(rng.normal(1.0, 0.12), 0.7, 1.5))
            rec["check_in_time"] = check_in
            rec["chair_start_time"] = chair_start
            rec["chair_end_time"] = chair_start + timedelta(minutes=duration)
        records.append(rec)
        return rec["key"]

    for _, visit in visits.iterrows():
        status = _draw_status(visit["visit_date"], visit["cycle_number"], rng)
        key = add(visit, visit["visit_date"], status, None)
        if status == "rescheduled":
            # The visit moves 1-7 business days later; the new slot can still be missed.
            new_date = _add_business_days(visit["visit_date"], int(rng.integers(1, 8)))
            if new_date <= config.AS_OF_DATE:
                new_status = _draw_status(new_date, visit["cycle_number"], rng)
                if new_status == "rescheduled":
                    new_status = "completed"
                add(visit, new_date, new_status, key)

    appts = pd.DataFrame(records).sort_values(["scheduled_start", "key"]).reset_index(drop=True)
    appts["appointment_id"] = [f"APT{i:06d}" for i in range(1, len(appts) + 1)]
    key_to_id = dict(zip(appts["key"], appts["appointment_id"], strict=True))
    appts["rescheduled_from_id"] = appts["original_key"].map(key_to_id)
    for col in ["check_in_time", "chair_start_time", "chair_end_time"]:
        appts[col] = pd.to_datetime(appts[col]).dt.round("min")
    return appts


def build_pharmacy_orders(appts: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """Simulate one pharmacy order per drug for completed and no-show appointments.

    Pre-made orders are placed the afternoon before the visit, so a no-show leaves a
    cancelled order behind. Same-day orders are placed after check-in (after labs).
    Cancelled and rescheduled appointments are assumed to be caught before ordering.
    """
    rows: list[dict] = []
    for a in appts.itertuples(index=False):
        if a.status not in ("completed", "no_show"):
            continue
        premade = a.status == "no_show" or rng.random() < PREMADE_ORDER_PROB
        for code in (*a.drugs, ANTIEMETIC):
            if premade:
                day_before = _previous_weekday(a.scheduled_start.date())
                order_time = datetime.combine(day_before, datetime.min.time()) + timedelta(
                    minutes=int(rng.integers(13 * 60, 17 * 60))
                )
            else:
                order_time = a.check_in_time + timedelta(minutes=int(rng.integers(10, 41)))
            verified = order_time + timedelta(minutes=_lognormal_minutes(VERIFY_MEDIAN, 0.6, rng))
            if a.status == "no_show":
                dispensed, status = pd.NaT, "cancelled"
            else:
                dispensed = verified + timedelta(
                    minutes=_lognormal_minutes(DISPENSE_MEDIAN, 0.5, rng)
                )
                status = "dispensed"
            rows.append(
                {
                    "appointment_id": a.appointment_id,
                    "patient_id": a.patient_id,
                    "medication_code": code,
                    "medication_description": DRUGS[code],
                    "order_time": order_time,
                    "verified_time": verified,
                    "dispensed_time": dispensed,
                    "order_status": status,
                }
            )
    orders = pd.DataFrame(rows).sort_values(["order_time", "appointment_id"]).reset_index(drop=True)
    orders.insert(0, "order_id", [f"ORD{i:07d}" for i in range(1, len(orders) + 1)])
    for col in ["order_time", "verified_time", "dispensed_time"]:
        orders[col] = pd.to_datetime(orders[col]).dt.round("min")
    return orders


def simulate_operations(cohort: pd.DataFrame, seed: int = config.SEED) -> dict[str, pd.DataFrame]:
    """Build clean clinics, infusion_appointments and pharmacy_orders tables.

    Args:
        cohort: one row per oncology patient with patient_id, cancer_type,
            diagnosis_date and death_date (NaT if alive).
        seed: random seed; the same seed and cohort always give the same tables.

    Returns:
        Dict of table name to DataFrame, before any data-quality issues are injected.
    """
    rng = np.random.default_rng(seed)
    cohort = cohort.sort_values("patient_id").reset_index(drop=True)
    appts = build_appointments(cohort, rng)
    orders = build_pharmacy_orders(appts, rng)
    appts_out = appts[
        [
            "appointment_id",
            "patient_id",
            "clinic_name",
            "scheduled_start",
            "check_in_time",
            "chair_start_time",
            "chair_end_time",
            "status",
            "regimen",
            "cycle_number",
            "rescheduled_from_id",
        ]
    ]
    logger.info("Simulated %d appointments and %d orders", len(appts_out), len(orders))
    return {
        "clinics": CLINICS.copy(),
        "infusion_appointments": appts_out,
        "pharmacy_orders": orders,
    }


# --------------------------------------------------------------------------------------
# Data-quality injection
# --------------------------------------------------------------------------------------

CLINIC_NAME_VARIANT = ("North Shore Infusion", "Northshore Infusion Ctr")
UNDOCUMENTED_STATUS = "ANS"  # looks like "arrived, not seen"; deliberately not in any docs


def inject_issues(
    tables: dict[str, pd.DataFrame], seed: int = config.SEED
) -> tuple[dict[str, pd.DataFrame], dict]:
    """Damage a copy of the clean tables with realistic data-quality problems.

    Returns the damaged tables and a log describing every change (IDs included), so the
    readiness report can be checked against what was actually injected.
    """
    rng = np.random.default_rng(seed + 1)
    appts = tables["infusion_appointments"].copy()
    orders = tables["pharmacy_orders"].copy()
    log: dict = {"seed": seed, "issues": []}

    def sample_ids(frame: pd.DataFrame, frac: float) -> list[str]:
        n = max(1, round(len(frame) * frac))
        return sorted(rng.choice(frame["appointment_id"], size=n, replace=False).tolist())

    # 1. Undocumented status code: a completed visit where the patient checked in but no
    #    chair start was recorded. Applied first so later issues don't overlap with it.
    completed = appts[appts["status"] == "completed"]
    ans_ids = sample_ids(completed, 0.006)
    mask = appts["appointment_id"].isin(ans_ids)
    appts.loc[mask, "status"] = UNDOCUMENTED_STATUS
    appts.loc[mask, ["chair_start_time", "chair_end_time"]] = pd.NaT
    orders.loc[orders["appointment_id"].isin(ans_ids), ["dispensed_time"]] = pd.NaT
    orders.loc[orders["appointment_id"].isin(ans_ids), "order_status"] = "cancelled"
    log["issues"].append(
        {
            "issue": "undocumented_status_code",
            "table": "infusion_appointments",
            "column": "status",
            "detail": f"status '{UNDOCUMENTED_STATUS}' used but not defined anywhere; "
            "rows have check-in but no chair times; their orders set to cancelled",
            "count": len(ans_ids),
            "ids": ans_ids,
        }
    )

    # 2. Missing check-in times on completed visits (front desk skipped the step).
    completed = appts[appts["status"] == "completed"]
    missing_ids = sample_ids(completed, 0.04)
    appts.loc[appts["appointment_id"].isin(missing_ids), "check_in_time"] = pd.NaT
    log["issues"].append(
        {
            "issue": "missing_check_in_time",
            "table": "infusion_appointments",
            "column": "check_in_time",
            "detail": "check_in_time set to NULL on completed appointments",
            "count": len(missing_ids),
            "ids": missing_ids,
        }
    )

    # 3. Check-in recorded after chair start (late badge scan / manual back-entry).
    completed = appts[(appts["status"] == "completed") & appts["check_in_time"].notna()]
    late_ids = sample_ids(completed, 0.01)
    late_mask = appts["appointment_id"].isin(late_ids)
    late_minutes = pd.to_timedelta(rng.integers(5, 41, size=int(late_mask.sum())), unit="min")
    appts.loc[late_mask, "check_in_time"] = appts.loc[late_mask, "chair_start_time"] + late_minutes
    log["issues"].append(
        {
            "issue": "check_in_after_chair_start",
            "table": "infusion_appointments",
            "column": "check_in_time",
            "detail": "check_in_time moved to 5-40 minutes after chair_start_time",
            "count": len(late_ids),
            "ids": late_ids,
        }
    )

    # 4. One clinic spelled two ways (free-text department field in the scheduling export).
    original, variant = CLINIC_NAME_VARIANT
    clinic_rows = appts[appts["clinic_name"] == original]
    variant_ids = sample_ids(clinic_rows, 0.2)
    appts.loc[appts["appointment_id"].isin(variant_ids), "clinic_name"] = variant
    log["issues"].append(
        {
            "issue": "clinic_name_two_spellings",
            "table": "infusion_appointments",
            "column": "clinic_name",
            "detail": f"'{original}' written as '{variant}' on some rows",
            "count": len(variant_ids),
            "ids": variant_ids,
        }
    )

    # 5. Duplicated pharmacy order rows (exact copies, same order_id) from a re-sent feed.
    n_dup = round(len(orders) * 0.02)
    dup_ids = sorted(rng.choice(orders["order_id"], size=n_dup, replace=False).tolist())
    dups = orders[orders["order_id"].isin(dup_ids)]
    orders = (
        pd.concat([orders, dups]).sort_values(["order_time", "order_id"]).reset_index(drop=True)
    )
    log["issues"].append(
        {
            "issue": "duplicated_order_rows",
            "table": "pharmacy_orders",
            "column": "order_id",
            "detail": "exact duplicate rows appended (same order_id and values)",
            "count": n_dup,
            "ids": dup_ids,
        }
    )

    damaged = {"clinics": tables["clinics"].copy(), "infusion_appointments": appts}
    damaged["pharmacy_orders"] = orders
    for issue in log["issues"]:
        logger.info("Injected %s: %d rows", issue["issue"], issue["count"])
    return damaged, log
