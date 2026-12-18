"""Tests for readiness rule checks on a tiny hand-built database."""

from collections.abc import Iterator

import duckdb
import pytest

from oncoquery.readiness import CHECKS, run_checks

NEEDED = {
    "appt_undefined_status",
    "appt_unknown_clinic_name",
    "appt_completed_missing_check_in",
    "appt_check_in_after_chair_start",
    "order_exact_duplicate_rows",
}


@pytest.fixture()
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    c = duckdb.connect()
    c.execute("create schema raw")
    c.execute("create table raw.clinics as select 'CL01' clinic_id, 'A Clinic' clinic_name")
    c.execute("""
        create table raw.infusion_appointments as
        select appointment_id, clinic_name, status, check_in_raw::timestamp check_in_time,
               chair_start_raw::timestamp chair_start_time from (values
          ('A1', 'A Clinic',  'completed', '2025-01-06 09:00', '2025-01-06 09:20'),
          ('A2', 'A Clinc',   'completed', null,                         '2025-01-06 10:20'),
          ('A3', 'A Clinic',  'ANS',       '2025-01-06 11:00', null),
          ('A4', 'A Clinic',  'completed', '2025-01-06 12:30', '2025-01-06 12:10')
        ) t(appointment_id, clinic_name, status, check_in_raw, chair_start_raw)
        """)
    c.execute("""
        create table raw.pharmacy_orders as select * from (values
          ('O1', 'A1'), ('O1', 'A1'), ('O1', 'A1'), ('O2', 'A4')
        ) t(order_id, appointment_id)
        """)
    yield c
    c.close()


def test_checks_find_each_planted_problem(con: duckdb.DuckDBPyConnection) -> None:
    checks = tuple(c for c in CHECKS if c.key in NEEDED)
    results = run_checks(con, checks).set_index("key")
    assert results.loc["appt_undefined_status", "offending_ids"] == ["A3"]
    assert results.loc["appt_unknown_clinic_name", "offending_ids"] == ["A2"]
    assert results.loc["appt_completed_missing_check_in", "offending_ids"] == ["A2"]
    assert results.loc["appt_check_in_after_chair_start", "offending_ids"] == ["A4"]
    # Three copies of O1 = two surplus rows.
    assert results.loc["order_exact_duplicate_rows", "rows_affected"] == 2
