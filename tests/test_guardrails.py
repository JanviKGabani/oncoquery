"""Tests for SQL guardrails and review flags."""

import pandas as pd
import pytest

from oncoquery.guardrails import GuardrailError, review_reasons, unknown_terms, validate_sql

ALLOWED = {"marts.a", "marts.b"}


@pytest.mark.parametrize(
    "sql",
    [
        "select * from marts.a",
        "SELECT * FROM MARTS.A",
        "with x as (select * from marts.a) select * from x",
        "select * from marts.a union all select * from marts.b",
        "select * from (select * from marts.a) t",
    ],
)
def test_accepts_selects_on_allowed_tables(sql: str) -> None:
    assert validate_sql(sql, ALLOWED).tables


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("", "No SQL"),
        ("insert into marts.a values (1)", "Only SELECT"),
        ("delete from marts.a", "Only SELECT"),
        ("drop table marts.a", "Only SELECT"),
        ("select 1; drop table marts.a", "exactly one statement"),
        ("with d as (delete from marts.a returning *) select * from d", "DELETE"),
        ("select * from raw.patients", "not allowed"),
        ("select * from staging.stg_patients", "not allowed"),
        ("select * from a", "not allowed"),  # unqualified names must match the allowlist
        ("select * from read_csv('x.csv')", "read_csv"),
        ("select * from range(10)", "Table function"),
        ("select getenv('HOME') from marts.a", "getenv"),
        ("attach 'other.db'", "Only SELECT"),
        ("pragma database_list", "Only SELECT"),
        ("copy (select 1) to 'x.csv'", "Only SELECT"),
        ("select 1", "does not read any allowed table"),
        ("selec * form marts.a", "could not be parsed"),
    ],
)
def test_rejects_unsafe_sql(sql: str, message: str) -> None:
    with pytest.raises(GuardrailError, match=message):
        validate_sql(sql, ALLOWED)


def test_adds_limit_only_when_missing() -> None:
    added = validate_sql("select * from marts.a", ALLOWED, row_limit=50)
    assert added.limit_added and added.sql.endswith("LIMIT 50")
    kept = validate_sql("select * from marts.a limit 5", ALLOWED)
    assert not kept.limit_added and kept.sql.endswith("LIMIT 5")


def test_unknown_terms_matching() -> None:
    known = {"no show rate", "infusion wait time", "chair utilization"}
    terms = ["No-show rate", "wait time", "readmission rate", "Chair Utilization"]
    assert unknown_terms(terms, known) == ["readmission rate"]


def test_review_reasons() -> None:
    empty = pd.DataFrame()
    reasons = review_reasons(
        retried=True,
        tables=("marts.a", "marts.b", "marts.c", "marts.d"),
        result=empty,
        unknown_business_terms=["readmission rate"],
        table_threshold=3,
    )
    assert len(reasons) == 4
    assert (
        review_reasons(
            retried=False,
            tables=("marts.a",),
            result=pd.DataFrame({"x": [1]}),
            unknown_business_terms=[],
        )
        == []
    )
