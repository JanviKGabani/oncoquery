"""Tests for the simulated operations layer."""

from datetime import date

import pandas as pd
import pytest

from oncoquery.simulate import classify_cancer, inject_issues, simulate_operations


@pytest.fixture(scope="module")
def cohort() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "patient_id": [f"P{i:03d}" for i in range(60)],
            "cancer_type": ["breast", "colorectal", "lung", "head_and_neck"] * 15,
            "diagnosis_date": [date(2025, 1, 1)] * 60,
            "death_date": [pd.NaT] * 60,
        }
    )


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("Malignant neoplasm of breast (disorder)", "breast"),
        ("Non-small cell lung cancer (disorder)", "lung"),
        ("Malignant neoplasm of colon (disorder)", "colorectal"),
        ("Neoplasm of prostate (disorder)", "prostate"),
        ("Acute myeloblastic leukemia  in remission", "hematologic"),
        ("Malignant neoplasm of base of tongue", "head_and_neck"),
        ("Malignant neoplasm of cerebellum", "other"),
    ],
)
def test_classify_cancer(description: str, expected: str) -> None:
    assert classify_cancer(description) == expected


def test_simulation_is_deterministic(cohort: pd.DataFrame) -> None:
    a = simulate_operations(cohort, seed=7)
    b = simulate_operations(cohort, seed=7)
    for name in a:
        pd.testing.assert_frame_equal(a[name], b[name])


def test_clean_tables_have_no_injected_problems(cohort: pd.DataFrame) -> None:
    tables = simulate_operations(cohort, seed=7)
    appts = tables["infusion_appointments"]
    completed = appts[appts["status"] == "completed"]
    assert completed["check_in_time"].notna().all()
    assert (completed["check_in_time"] <= completed["chair_start_time"]).all()
    assert set(appts["clinic_name"]) <= set(tables["clinics"]["clinic_name"])
    assert tables["pharmacy_orders"]["order_id"].is_unique


def test_injection_log_matches_damage(cohort: pd.DataFrame) -> None:
    clean = simulate_operations(cohort, seed=7)
    damaged, log = inject_issues(clean, seed=7)
    issues = {i["issue"]: i for i in log["issues"]}
    appts = damaged["infusion_appointments"]
    orders = damaged["pharmacy_orders"]

    assert len(orders) - len(clean["pharmacy_orders"]) == issues["duplicated_order_rows"]["count"]
    ans = appts.loc[appts["status"] == "ANS", "appointment_id"]
    assert sorted(ans) == issues["undocumented_status_code"]["ids"]
    late = appts.loc[appts["check_in_time"] > appts["chair_start_time"], "appointment_id"]
    assert sorted(late) == issues["check_in_after_chair_start"]["ids"]
