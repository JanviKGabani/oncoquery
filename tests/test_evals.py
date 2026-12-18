"""Tests for eval scoring, the run file format and regression comparison."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from oncoquery.assistant import Answer
from oncoquery.evals import (
    Question,
    compare_runs,
    list_runs,
    load_questions,
    results_match,
    run_suite,
    score,
    summarize,
    values_close,
)
from oncoquery.llm import SqlDraft


# ---------------------------------------------------------------- value and result matching
@pytest.mark.parametrize(
    ("golden", "generated", "scale", "expected"),
    [
        (271.0, 271.0, 1, True),
        (271.0, 272.0, 1, False),  # counts must be exact
        (0.0593, 0.059304, 1, True),  # extra precision is fine
        (0.0593, 0.059, 1, True),  # one decimal coarser is fine
        (0.0593, 0.06, 1, False),  # two decimals coarser is not
        (0.0593, 0.0591, 1, False),  # naive average of monthly rates
        (0.0593, 5.93, 100, True),  # percentage for a fraction
        (37.1, 37.08, 1, True),
        (37.1, 36.5, 1, False),
        ("2026-01-01", "2026-01", 1, True),
        ("north shore", "north shore", 1, True),
        (None, None, 1, True),
        (None, 0.0, 1, False),
    ],
)
def test_values_close(golden: object, generated: object, scale: float, expected: bool) -> None:
    assert values_close(golden, generated, scale) is expected


def test_results_match_ignores_order_names_and_extra_columns() -> None:
    golden = pd.DataFrame({"clinic_name": ["A", "B"], "rate": [0.0774, 0.0633]})
    generated = pd.DataFrame(
        {"n": [10, 20], "Clinic": ["b", "a"], "pct": [6.33, 7.74]}  # reordered, percent
    )
    assert results_match(golden, generated) == (True, "")


def test_results_match_rejects_swapped_rows() -> None:
    golden = pd.DataFrame({"clinic": ["A", "B"], "rate": [0.1, 0.2]})
    generated = pd.DataFrame({"clinic": ["A", "B"], "rate": [0.2, 0.1]})
    matched, reason = results_match(golden, generated)
    assert not matched and "row by row" in reason


def test_results_match_dates_and_row_counts() -> None:
    golden = pd.DataFrame({"month": [pd.Timestamp("2026-01-01")], "x": [1.0]})
    assert results_match(golden, pd.DataFrame({"m": ["2026-01"], "x": [1]}))[0]
    assert results_match(golden, pd.DataFrame({"m": [date(2026, 1, 1)], "x": [1]}))[0]
    assert not results_match(golden, pd.DataFrame({"x": [1, 2]}))[0]


# ---------------------------------------------------------------- scoring
def _q(pass_if: str = "result_match", golden_sql: str | None = "select 1") -> Question:
    return Question("X01", "aggregation", "q?", golden_sql, pass_if, ("marts.a",))


def test_unanswerable_passes_only_when_not_confident() -> None:
    q = _q("decline_or_flag", None)
    for status, expected in [("declined", True), ("needs_review", True), ("answered", False)]:
        row = score(q, Answer("q?", status=status), None)
        assert row["passed"] is expected
    assert score(q, Answer("q?", status="answered"), None)["failure_category"] == (
        "should_have_declined"
    )


def test_failure_categories() -> None:
    golden = pd.DataFrame({"x": [1.0]})
    q = _q(golden_sql="select x from marts.a where month = date '2026-11-01'")
    declined = score(q, Answer("q?", status="declined"), golden)
    assert declined["failure_category"] == "unnecessary_decline"
    bad_col = Answer("q?", status="error", errors=['Binder Error: Referenced column "y" not found'])
    assert score(q, bad_col, golden)["failure_category"] == "hallucinated_column"
    wrong_month = Answer(
        "q?",
        status="answered",
        sql="select x from marts.a where month = date '2026-10-01'",
        tables=("marts.a",),
        result=pd.DataFrame({"x": [2.0]}),
    )
    assert score(q, wrong_month, golden)["failure_category"] == "wrong_time_filter"


# ---------------------------------------------------------------- full run with fakes
class OracleAssistant:
    """Answers with the golden SQL (or declines), through the real guardrails and DB."""

    def __init__(self, golden_by_question: dict[str, str | None]) -> None:
        from oncoquery.assistant import Assistant

        drafts = {
            text: SqlDraft(
                can_answer=sql is not None,
                decline_reason="" if sql else "Not in the data.",
                sql=sql or "",
                business_terms=[],
                assumptions="",
            )
            for text, sql in golden_by_question.items()
        }

        def parse(**kwargs: object) -> SimpleNamespace:
            question = kwargs["messages"][0]["content"].removeprefix("Question: ")  # type: ignore[index]
            usage = SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0)
            return SimpleNamespace(
                parsed_output=drafts[question], usage=usage, stop_reason="end_turn"
            )

        client = SimpleNamespace(messages=SimpleNamespace(parse=parse))
        self._inner = Assistant(client=client, phrase=False)  # type: ignore[arg-type]

    def ask(self, question: str) -> Answer:
        return self._inner.ask(question)


def test_oracle_run_scores_100_percent(tmp_path: Path) -> None:
    """Golden SQL fed through the real pipeline must pass every question.

    This checks the test set itself: golden SQL passes the guardrails and the scorer
    agrees with it.
    """
    questions = load_questions()
    oracle = OracleAssistant({q.question: q.golden_sql for q in questions})
    path = run_suite("semantic", questions, lambda _: oracle, results_dir=tmp_path)  # type: ignore[arg-type,return-value]
    run = pd.read_csv(path)
    assert len(run) == 50
    failed = run.loc[~run["passed"], ["question_id", "mismatch_reason", "errors"]]
    assert failed.empty, failed.to_string()
    summary = summarize(run)
    assert summary["accuracy"] == 1.0
    assert path.name.endswith("_semantic.csv")


def test_regression_compare(tmp_path: Path) -> None:
    base = {"question": ["a", "b", "c"], "question_id": ["Q1", "Q2", "Q3"]}
    before = pd.DataFrame({**base, "passed": [True, True, False], "failure_category": ""})
    after = pd.DataFrame(
        {**base, "passed": [True, False, True], "failure_category": ["", "wrong_join", ""]}
    )
    diff = compare_runs(before, after)
    assert diff.to_dict("records") == [
        {
            "question_id": "Q2",
            "change": "newly_failing",
            "question": "b",
            "failure_category": "wrong_join",
        },
        {"question_id": "Q3", "change": "newly_passing", "question": "c", "failure_category": ""},
    ]


def test_list_runs_separates_configs(tmp_path: Path) -> None:
    for name in [
        "20260101_000000_semantic",
        "20260101_000000_no_semantic",
        "20260102_000000_semantic",
    ]:
        (tmp_path / f"{name}.csv").write_text("x\n")
    assert [p.name for p in list_runs("semantic", tmp_path)] == [
        "20260101_000000_semantic.csv",
        "20260102_000000_semantic.csv",
    ]
    assert len(list_runs("no_semantic", tmp_path)) == 1


def test_question_set_shape() -> None:
    questions = load_questions()
    assert len(questions) == 50
    assert sum(q.pass_if == "decline_or_flag" for q in questions) == 8


def test_readme_results_placeholder_and_table(tmp_path: Path) -> None:
    """The README block says 'no run' until a run file exists, then shows its numbers."""
    import importlib.util

    from oncoquery.evals import results_markdown

    assert "No evaluation run has been saved yet" in results_markdown(tmp_path)

    questions = load_questions()
    oracle = OracleAssistant({q.question: q.golden_sql for q in questions})
    run_suite("semantic", questions, lambda _: oracle, results_dir=tmp_path)  # type: ignore[arg-type,return-value]
    table = results_markdown(tmp_path)
    assert "| **Accuracy (50 questions)** | **100%** |" in table
    assert "Without definitions" not in table  # only configs with a run appear

    spec = importlib.util.spec_from_file_location(
        "update_readme_results",
        Path(__file__).resolve().parent.parent / "scripts" / "update_readme_results.py",
    )
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    readme = tmp_path / "README.md"
    readme.write_text(f"intro\n{module.START}\nold\n{module.END}\noutro\n")
    module.update(readme, tmp_path)
    text = readme.read_text()
    assert "old" not in text and "**100%**" in text and text.startswith("intro")
