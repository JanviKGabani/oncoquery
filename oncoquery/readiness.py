"""Data-readiness profiling for the raw schema.

Two kinds of output:
- `profile_table`: a generic per-column profile (nulls, distinct values, min/max).
- `run_checks`: targeted rule checks (duplicates, referential integrity, impossible
  timestamps, undefined codes). Each check is a SQL query that counts offending rows,
  so every number in the readiness report can be traced back to a query.

This module never reads the private injection log; that comparison happens separately
in notebook 02 so the checks can't "cheat".
"""

from __future__ import annotations

from dataclasses import dataclass

import duckdb
import pandas as pd

# Values the business has actually documented for appointment status. Anything else is
# "undefined" until a data owner explains it.
DOCUMENTED_STATUSES = ("completed", "no_show", "cancelled", "rescheduled")
DOCUMENTED_ORDER_STATUSES = ("dispensed", "cancelled")

RAW_TABLES = (
    "clinics",
    "infusion_appointments",
    "pharmacy_orders",
    "patients",
    "encounters",
    "conditions",
    "medications",
    "procedures",
    "providers",
    "organizations",
)


@dataclass(frozen=True)
class Check:
    """One data-quality rule. `sql` must return the offending rows."""

    key: str
    table: str
    severity: str  # "blocker" (breaks a metric), "warning" (needs a decision), "info"
    title: str
    sql: str
    affects: str  # which metrics/uses the problem would distort


def _status_list(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


CHECKS: tuple[Check, ...] = (
    # ---- infusion_appointments -------------------------------------------------------
    Check(
        "appt_pk_duplicates",
        "infusion_appointments",
        "blocker",
        "Duplicate appointment_id values",
        "select appointment_id from raw.infusion_appointments "
        "group by appointment_id having count(*) > 1",
        "every appointment count",
    ),
    Check(
        "appt_undefined_status",
        "infusion_appointments",
        "blocker",
        "Status codes that are not documented",
        f"select appointment_id, status from raw.infusion_appointments "
        f"where status not in ({_status_list(DOCUMENTED_STATUSES)})",
        "no-show rate, completion counts, utilization",
    ),
    Check(
        "appt_unknown_clinic_name",
        "infusion_appointments",
        "blocker",
        "clinic_name values that don't match the clinics table",
        "select a.appointment_id, a.clinic_name from raw.infusion_appointments a "
        "left join raw.clinics c using (clinic_name) where c.clinic_id is null",
        "anything grouped by clinic or site; chair utilization",
    ),
    Check(
        "appt_completed_missing_check_in",
        "infusion_appointments",
        "blocker",
        "Completed appointments with no check-in time",
        "select appointment_id from raw.infusion_appointments "
        "where status = 'completed' and check_in_time is null",
        "average infusion wait time",
    ),
    Check(
        "appt_check_in_after_chair_start",
        "infusion_appointments",
        "blocker",
        "Check-in recorded after the chair start (negative wait)",
        "select appointment_id, check_in_time, chair_start_time "
        "from raw.infusion_appointments where check_in_time > chair_start_time",
        "average infusion wait time",
    ),
    Check(
        "appt_completed_missing_chair_times",
        "infusion_appointments",
        "blocker",
        "Completed appointments with no chair start or chair end",
        "select appointment_id from raw.infusion_appointments "
        "where status = 'completed' and (chair_start_time is null or chair_end_time is null)",
        "wait time, chair utilization",
    ),
    Check(
        "appt_chair_end_before_start",
        "infusion_appointments",
        "blocker",
        "Chair end before chair start",
        "select appointment_id from raw.infusion_appointments "
        "where chair_end_time < chair_start_time",
        "chair utilization",
    ),
    Check(
        "appt_times_on_not_completed",
        "infusion_appointments",
        "warning",
        "Non-completed appointments that still have workflow timestamps",
        "select appointment_id, status from raw.infusion_appointments "
        "where status <> 'completed' "
        "and (check_in_time is not null or chair_start_time is not null)",
        "how to classify a visit that started but has a non-completed status",
    ),
    Check(
        "appt_check_in_far_from_schedule",
        "infusion_appointments",
        "warning",
        "Check-in more than 2 hours before or after the scheduled time",
        "select appointment_id from raw.infusion_appointments "
        "where abs(date_diff('minute', scheduled_start, check_in_time)) > 120",
        "on-time arrival, wait time",
    ),
    Check(
        "appt_long_wait",
        "infusion_appointments",
        "info",
        "Waits (check-in to chair start) over 3 hours",
        "select appointment_id from raw.infusion_appointments "
        "where date_diff('minute', check_in_time, chair_start_time) > 180",
        "average wait time (outliers)",
    ),
    Check(
        "appt_unknown_patient",
        "infusion_appointments",
        "blocker",
        "patient_id not found in patients",
        "select a.appointment_id from raw.infusion_appointments a "
        "left join raw.patients p on p.id = a.patient_id where p.id is null",
        "any patient-level metric",
    ),
    Check(
        "appt_after_death",
        "infusion_appointments",
        "warning",
        "Appointments scheduled after the patient's recorded death date",
        "select a.appointment_id from raw.infusion_appointments a "
        "join raw.patients p on p.id = a.patient_id "
        "where p.deathdate is not null and a.scheduled_start::date > p.deathdate",
        "trust in the patient master data",
    ),
    Check(
        "appt_bad_reschedule_link",
        "infusion_appointments",
        "warning",
        "rescheduled_from_id pointing to a missing or non-rescheduled appointment",
        "select a.appointment_id from raw.infusion_appointments a "
        "left join raw.infusion_appointments o on o.appointment_id = a.rescheduled_from_id "
        "where a.rescheduled_from_id is not null "
        "and (o.appointment_id is null or o.status <> 'rescheduled')",
        "reschedule chains, double counting of visits",
    ),
    Check(
        "appt_weekend",
        "infusion_appointments",
        "info",
        "Appointments scheduled on a weekend",
        "select appointment_id from raw.infusion_appointments "
        "where dayofweek(scheduled_start) in (0, 6)",
        "per-weekday metrics",
    ),
    # ---- pharmacy_orders --------------------------------------------------------------
    Check(
        "order_exact_duplicate_rows",
        "pharmacy_orders",
        "blocker",
        "Exact duplicate order rows (extra copies)",
        "select order_id, count(*) - 1 as extra_copies from raw.pharmacy_orders "
        "group by all having count(*) > 1",
        "order counts, pharmacy turnaround averages",
    ),
    Check(
        "order_unknown_appointment",
        "pharmacy_orders",
        "blocker",
        "appointment_id not found in infusion_appointments",
        "select o.order_id from raw.pharmacy_orders o "
        "left join raw.infusion_appointments a using (appointment_id) "
        "where a.appointment_id is null",
        "orders per visit, turnaround by clinic",
    ),
    Check(
        "order_patient_mismatch",
        "pharmacy_orders",
        "blocker",
        "Order patient_id differs from its appointment's patient_id",
        "select o.order_id from raw.pharmacy_orders o "
        "join raw.infusion_appointments a using (appointment_id) "
        "where o.patient_id <> a.patient_id",
        "patient-level medication history",
    ),
    Check(
        "order_undefined_status",
        "pharmacy_orders",
        "blocker",
        "Order status codes that are not documented",
        f"select order_id, order_status from raw.pharmacy_orders "
        f"where order_status not in ({_status_list(DOCUMENTED_ORDER_STATUSES)})",
        "turnaround, waste",
    ),
    Check(
        "order_verified_before_ordered",
        "pharmacy_orders",
        "blocker",
        "Verification time before order time",
        "select order_id from raw.pharmacy_orders where verified_time < order_time",
        "pharmacy turnaround",
    ),
    Check(
        "order_dispensed_before_verified",
        "pharmacy_orders",
        "blocker",
        "Dispense time before verification time",
        "select order_id from raw.pharmacy_orders where dispensed_time < verified_time",
        "pharmacy turnaround",
    ),
    Check(
        "order_dispensed_missing_time",
        "pharmacy_orders",
        "blocker",
        "Orders marked dispensed with no dispense time",
        "select order_id from raw.pharmacy_orders "
        "where order_status = 'dispensed' and dispensed_time is null",
        "pharmacy turnaround",
    ),
    Check(
        "order_dispensed_for_missed_visit",
        "pharmacy_orders",
        "warning",
        "Dispensed orders whose appointment was not completed",
        "select o.order_id, a.status from raw.pharmacy_orders o "
        "join raw.infusion_appointments a using (appointment_id) "
        "where o.order_status = 'dispensed' and a.status <> 'completed'",
        "drug waste, turnaround population",
    ),
    Check(
        "order_cancelled_for_completed_visit",
        "pharmacy_orders",
        "warning",
        "Cancelled orders on appointments that were completed",
        "select o.order_id from raw.pharmacy_orders o "
        "join raw.infusion_appointments a using (appointment_id) "
        "where o.order_status = 'cancelled' and a.status = 'completed'",
        "drug waste",
    ),
    Check(
        "order_premade_share",
        "pharmacy_orders",
        "info",
        "Orders placed on an earlier day than the appointment (pre-made)",
        "select o.order_id from raw.pharmacy_orders o "
        "join raw.infusion_appointments a using (appointment_id) "
        "where o.order_time::date < a.scheduled_start::date",
        "turnaround definition: pre-made orders are prepared a day ahead of the visit",
    ),
    # ---- Synthea tables ---------------------------------------------------------------
    Check(
        "patient_death_before_birth",
        "patients",
        "blocker",
        "Death date before birth date",
        "select id from raw.patients where deathdate < birthdate",
        "patient master data",
    ),
    Check(
        "encounter_stop_before_start",
        "encounters",
        "warning",
        "Encounter stop before start",
        "select id from raw.encounters where stop < start",
        "length-of-stay style metrics",
    ),
    Check(
        "encounter_unknown_patient",
        "encounters",
        "blocker",
        "Encounters whose patient is missing",
        "select e.id from raw.encounters e left join raw.patients p on p.id = e.patient "
        "where p.id is null",
        "joins from encounters to patients",
    ),
    Check(
        "encounter_unknown_provider",
        "encounters",
        "warning",
        "Encounters whose provider is missing",
        "select e.id from raw.encounters e left join raw.providers p on p.id = e.provider "
        "where p.id is null",
        "provider-level metrics",
    ),
    Check(
        "condition_stop_before_start",
        "conditions",
        "warning",
        "Condition stop date before start date",
        "select patient, code from raw.conditions where stop < start",
        "active-diagnosis logic",
    ),
    Check(
        "condition_unknown_encounter",
        "conditions",
        "warning",
        "Conditions whose encounter is not in the (trimmed) encounters table",
        "select c.patient, c.code from raw.conditions c "
        "left join raw.encounters e on e.id = c.encounter where e.id is null",
        "conditions-to-encounters joins (expected: encounters are trimmed to 2022-12-01+)",
    ),
    Check(
        "medication_unknown_encounter",
        "medications",
        "warning",
        "Medications whose encounter is missing",
        "select m.patient, m.code from raw.medications m "
        "left join raw.encounters e on e.id = m.encounter where e.id is null",
        "medication-to-encounter joins",
    ),
)


def connect(db_path: str) -> duckdb.DuckDBPyConnection:
    """Open the database read-only; profiling must never change the data."""
    return duckdb.connect(db_path, read_only=True)


def row_count(con: duckdb.DuckDBPyConnection, table: str) -> int:
    """Number of rows in raw.<table>."""
    return con.execute(f"select count(*) from raw.{table}").fetchall()[0][0]


def profile_table(con: duckdb.DuckDBPyConnection, table: str) -> pd.DataFrame:
    """Per-column profile: type, null count/%, distinct count, min, max.

    Returns one row per column of raw.<table>.
    """
    n = row_count(con, table)
    rows = []
    for col, dtype, *_ in con.execute(f"describe raw.{table}").fetchall():
        nulls, distinct, lo, hi = con.execute(
            f'select count(*) - count("{col}"), count(distinct "{col}"), '
            f'min("{col}")::varchar, max("{col}")::varchar from raw.{table}'
        ).fetchall()[0]
        rows.append(
            {
                "table": table,
                "column": col,
                "type": dtype,
                "nulls": nulls,
                "null_pct": round(100 * nulls / n, 2) if n else 0.0,
                "distinct": distinct,
                "min": lo,
                "max": hi,
            }
        )
    return pd.DataFrame(rows)


def run_checks(con: duckdb.DuckDBPyConnection, checks: tuple[Check, ...] = CHECKS) -> pd.DataFrame:
    """Run every rule check and return counts, % of table, and a few example IDs."""
    rows = []
    for check in checks:
        offending = con.execute(check.sql).df()
        if "extra_copies" in offending.columns:
            # For duplicates, the number that matters is how many rows are surplus.
            count = int(offending["extra_copies"].sum())
        else:
            count = len(offending)
        total = row_count(con, check.table)
        rows.append(
            {
                "key": check.key,
                "table": check.table,
                "severity": check.severity,
                "title": check.title,
                "rows_affected": count,
                "pct_of_table": round(100 * count / total, 2) if total else 0.0,
                "examples": ", ".join(offending.iloc[:3, 0].astype(str)),
                "affects": check.affects,
                "offending_ids": offending.iloc[:, 0].astype(str).tolist(),
            }
        )
    return pd.DataFrame(rows)


def value_counts(con: duckdb.DuckDBPyConnection, table: str, column: str) -> pd.DataFrame:
    """Distinct values and counts for a categorical column."""
    return con.execute(
        f'select "{column}" as value, count(*) as n from raw.{table} group by 1 order by 2 desc'
    ).df()


def timestamp_types(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """List timestamp columns and whether they carry a time zone.

    Synthea exports UTC timestamps; the scheduling and pharmacy feeds have local times
    with no zone. Mixing them silently shifts times by 4-5 hours.
    """
    return con.execute(
        "select table_name, column_name, data_type from information_schema.columns "
        "where table_schema = 'raw' and data_type like 'TIMESTAMP%' order by 1, 2"
    ).df()


# --------------------------------------------------------------------------------------
# Validation against the private injection log (notebook 02 only)
# --------------------------------------------------------------------------------------

# Which check is expected to catch which injected issue.
INJECTION_TO_CHECK = {
    "undocumented_status_code": "appt_undefined_status",
    "missing_check_in_time": "appt_completed_missing_check_in",
    "check_in_after_chair_start": "appt_check_in_after_chair_start",
    "clinic_name_two_spellings": "appt_unknown_clinic_name",
    "duplicated_order_rows": "order_exact_duplicate_rows",
}


def validate_against_log(results: pd.DataFrame, log: dict) -> pd.DataFrame:
    """Compare the IDs each check flagged with the IDs that were injected.

    Recall = share of injected rows the check found. Precision = share of flagged rows
    that were really injected (anything else is an organic issue or a false alarm).
    """
    by_key = results.set_index("key")
    rows = []
    for issue in log["issues"]:
        check_key = INJECTION_TO_CHECK[issue["issue"]]
        injected = set(issue["ids"])
        flagged = set(by_key.loc[check_key, "offending_ids"])
        found = injected & flagged
        rows.append(
            {
                "injected_issue": issue["issue"],
                "check": check_key,
                "injected_rows": len(injected),
                "flagged_rows": len(flagged),
                "found": len(found),
                "recall_pct": round(100 * len(found) / len(injected), 1),
                "precision_pct": round(100 * len(found) / len(flagged), 1) if flagged else 0.0,
            }
        )
    return pd.DataFrame(rows)
