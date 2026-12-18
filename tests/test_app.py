"""Smoke tests for the Streamlit pages using Streamlit's AppTest (no browser, no API key)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from oncoquery import evals

PAGES = Path(__file__).resolve().parent.parent / "app" / "pages"


@pytest.fixture(autouse=True)
def no_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


@pytest.mark.parametrize("page", ["ask", "readiness", "how_to_use", "about", "evaluation"])
def test_page_renders_without_errors(page: str) -> None:
    at = AppTest.from_file(str(PAGES / f"{page}.py"), default_timeout=60).run()
    assert not at.exception, at.exception


def test_ask_without_key_explains_instead_of_answering() -> None:
    at = AppTest.from_file(str(PAGES / "ask.py"), default_timeout=60).run()
    at.text_input(key="question").set_value("How many pharmacy orders were placed in 2025?")
    at.button[0].click().run()  # the form's Ask button
    texts = " ".join(i.value for i in at.info)
    assert "Live answers are turned off" in texts


def test_example_without_key_shows_labeled_reference_answer() -> None:
    """Examples show the test set's golden SQL and real result, labeled as not AI-written."""
    at = AppTest.from_file(str(PAGES / "ask.py"), default_timeout=60).run()
    at.text_input(key="question").set_value("What was the no-show rate last month?")
    at.button[0].click().run()
    assert not at.exception, at.exception
    captions = " ".join(c.value for c in at.caption)
    assert "T02" in captions and "not written by the AI" in captions
    assert any(e.label == "Show SQL" for e in at.expander)
    assert at.dataframe[0].value.shape == (1, 1)


def test_every_example_has_a_reference_answer() -> None:
    from app.common import EXAMPLE_QUESTIONS, normalize_question, reference_answer

    for question in EXAMPLE_QUESTIONS:
        answer = reference_answer(normalize_question(question))
        assert answer is not None and answer["reference"], question
        assert answer["status"] in ("answered", "declined")


def test_evaluation_page_reads_saved_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test-only run files in a temp folder; real results are never touched."""
    questions = evals.load_questions()

    def fake_run(config: str, passed_every: int) -> Path:
        rows = [
            {
                "run_id": f"20260101_000000_{config}",
                "config": config,
                "model": "test",
                "question_id": q.id,
                "category": q.category,
                "question": q.question,
                "pass_if": q.pass_if,
                "passed": i % passed_every != 0,
                "status": "answered",
                "flagged": False,
                "failure_category": "" if i % passed_every else "wrong_join",
                "generated_sql": "",
                "input_tokens": 1,
                "output_tokens": 1,
            }
            for i, q in enumerate(questions)
        ]
        path = tmp_path / f"20260101_000000_{config}.csv"
        pd.DataFrame(rows).to_csv(path, index=False)
        return path

    files = {"semantic": [fake_run("semantic", 10)], "no_semantic": [fake_run("no_semantic", 3)]}
    monkeypatch.setattr(evals, "list_runs", lambda name=None, results_dir=None: files[name])
    st.cache_data.clear()  # the page caches loaded runs; drop any from earlier tests

    at = AppTest.from_file(str(PAGES / "evaluation.py"), default_timeout=60).run()
    assert not at.exception, at.exception
    accuracies = [m.value for m in at.metric if m.label == "Accuracy"]
    assert accuracies == ["90%", "66%"]  # 45/50 and 33/50 from the fixture above


def test_ask_shows_answer_card_from_saved_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A saved answer renders as a card with the review reason, SQL and definition."""
    import json

    from app import common

    # Test-only fixture: the shape of a saved answer, not a real model output.
    saved = {
        "answers": [
            {
                "question": "Test question?",
                "status": "needs_review",
                "answer": "Fixture answer text.",
                "sql": "select 1 as x",
                "result": {"columns": ["x"], "data": [[1]]},
                "definitions": [{"label": "No-show rate", "definition": "d", "formula": "f"}],
                "review_reasons": ["Fixture review reason."],
                "assumptions": "",
                "model": "fixture",
            }
        ]
    }
    path = tmp_path / "demo_answers.json"
    path.write_text(json.dumps(saved))
    monkeypatch.setattr(common, "DEMO_ANSWERS_PATH", path)
    st.cache_data.clear()

    at = AppTest.from_file(str(PAGES / "ask.py"), default_timeout=60).run()
    at.text_input(key="question").set_value("test question")
    at.button[0].click().run()
    assert not at.exception, at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "Fixture answer text." in text and "Fixture review reason." in text
    labels = [e.label for e in at.expander]
    assert "Show SQL" in labels and "Show definition used" in labels
    st.cache_data.clear()
