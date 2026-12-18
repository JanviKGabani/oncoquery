"""Shared helpers for the Streamlit pages: secrets, answer cache, demo answers, styling."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from oncoquery import config, db, evals
from oncoquery.assistant import Answer
from oncoquery.guardrails import validate_sql
from oncoquery.semantic import load_semantic_layer

ROOT = config.ROOT
DEMO_ANSWERS_PATH = ROOT / "app" / "demo_answers.json"
LIVE_CALLS_PER_SESSION = 10

# Two series colors (validated categorical slots 1 and 2): with vs without definitions.
COLOR_SEMANTIC = "#257de0"
COLOR_NO_SEMANTIC = "#f47230"
COLOR_SINGLE = "#257de0"

# Example question -> test-set question with the same meaning (evals/questions.yaml).
# Without an API key, these examples show the test set's hand-checked SQL and its real
# result, clearly labeled as a reference answer rather than an AI answer.
EXAMPLES = {
    "What was the no-show rate last month?": "T02",
    "What was the average infusion wait time last month?": "T01",
    "Which clinic has the highest no-show rate overall?": "A07",
    "What was chair utilization for each clinic last quarter?": "T05",
    "How many new oncology patients so far in 2026?": "T04",
    "Patient satisfaction score at North Shore Infusion?": "U01",
}
EXAMPLE_QUESTIONS = list(EXAMPLES)


# Small layout touches the theme can't express: a readable content width, tighter top
# spacing, and the header block. Kept short on purpose; colors live in config.toml.
_CSS = """
<style>
.block-container {max-width: 1080px; padding-top: 2.2rem; padding-bottom: 4rem;}
.oq-eyebrow {color: #1f5f8b; font-size: 0.8rem; font-weight: 600; letter-spacing: 0.06em;
  text-transform: uppercase; margin-bottom: 0.1rem;}
.oq-subtitle {color: #4a5a6a; font-size: 1.05rem; margin-top: -0.4rem; max-width: 46rem;}
.oq-brand {font-size: 1.25rem; font-weight: 700; color: #1d2733; margin: 0;}
.oq-brand span {color: #1f5f8b;}
.oq-tagline {color: #5b6b7a; font-size: 0.85rem; margin: 0.1rem 0 0.4rem 0;}
@media (max-width: 640px) {.block-container {padding-top: 3.4rem;}}
</style>
"""


def apply_style() -> None:
    """Inject the shared CSS. Called once per run from Home.py."""
    st.html(_CSS)


def page_header(eyebrow: str, title: str, subtitle: str) -> None:
    """Consistent page top: small section label, title, one-line purpose, synthetic badge."""
    st.html(f'<div class="oq-eyebrow">{eyebrow}</div>')
    st.title(title, anchor=False)
    st.html(f'<p class="oq-subtitle">{subtitle}</p>')
    synthetic_notice()


def synthetic_notice() -> None:
    """The simulated-data label every page shows."""
    st.badge(
        "Simulated data only. No real patients.",
        icon=":material/shield:",
        color="gray",
    )


def api_key() -> str | None:
    """Claude API key from Streamlit secrets (deployed) or the environment (local)."""
    try:
        key = st.secrets["ANTHROPIC_API_KEY"]
    except (KeyError, FileNotFoundError, StreamlitSecretNotFoundError):
        key = os.getenv("ANTHROPIC_API_KEY")
    return key or None


def normalize_question(question: str) -> str:
    """Lower-case, single-spaced, no trailing punctuation: the cache key for a question."""
    return re.sub(r"\s+", " ", question.strip().lower()).rstrip("?.! ")


def answer_to_dict(ans: Answer, model: str) -> dict[str, Any]:
    """Serializable form of an Answer (for the cache and demo_answers.json)."""
    result = None
    if ans.result is not None:
        frame = ans.result.copy()
        for col in frame.columns:
            if pd.api.types.is_datetime64_any_dtype(frame[col]):
                frame[col] = frame[col].dt.strftime("%Y-%m-%d")
        result = json.loads(frame.to_json(orient="split", index=False, date_format="iso"))
    return {
        "question": ans.question,
        "status": ans.status,
        "answer": ans.answer,
        "sql": ans.sql,
        "result": result,
        "definitions": [
            {"label": m.label, "definition": m.definition, "formula": m.formula}
            for m in ans.definitions
        ],
        "review_reasons": ans.review_reasons,
        "assumptions": ans.assumptions,
        "model": model,
        "input_tokens": ans.usage.input_tokens,
        "output_tokens": ans.usage.output_tokens,
        "seconds": ans.seconds,
    }


def result_frame(answer: dict[str, Any]) -> pd.DataFrame | None:
    """Rebuild the result table from a serialized answer."""
    if not answer.get("result"):
        return None
    return pd.DataFrame(answer["result"]["data"], columns=answer["result"]["columns"])


@st.cache_data(show_spinner=False)
def load_demo_answers() -> dict[str, dict[str, Any]]:
    """Cached answers to the example questions, produced by a real run (may be empty)."""
    if not DEMO_ANSWERS_PATH.exists():
        return {}
    data = json.loads(Path(DEMO_ANSWERS_PATH).read_text())
    return {normalize_question(a["question"]): a for a in data.get("answers", [])}


@st.cache_resource
def shared_answer_cache() -> dict[tuple[str, bool], dict[str, Any]]:
    """Answers shared across all sessions, so a repeated question costs nothing."""
    return {}


def read_doc(name: str) -> str:
    """Markdown from docs/, without its first-level heading (pages add their own)."""
    text = (ROOT / "docs" / name).read_text()
    return re.sub(r"^# .*\n", "", text, count=1)


def _headline(table: pd.DataFrame) -> str:
    """One-line summary for a single-value result; tables with more rows speak for themselves."""
    if table.shape != (1, 1):
        return f"{len(table)} rows, shown in the table below."
    col, value = table.columns[0], table.iat[0, 0]
    label = col.replace("_", " ").capitalize()
    if isinstance(value, float) and ("rate" in col or "utilization" in col):
        return f"{label}: {value:.1%}"
    if isinstance(value, float) and value.is_integer():
        return f"{label}: {int(value):,}"
    if isinstance(value, float):
        return f"{label}: {value:,.1f}"
    return f"{label}: {value}"


@st.cache_data(show_spinner=False)
def reference_answer(question: str) -> dict[str, Any] | None:
    """Hand-checked answer from the test set for an example question, or None.

    The golden SQL still goes through the same guardrails and read-only connection as
    the assistant's SQL, so the numbers come from the database, not from a file.
    """
    qid = next((i for q, i in EXAMPLES.items() if normalize_question(q) == question), None)
    if qid is None:
        return None
    item = next(q for q in evals.load_questions() if q.id == qid)
    base = {
        "question": item.question,
        "reference": True,
        "test_id": item.id,
        "model": None,
        "review_reasons": [],
        "assumptions": "",
    }
    if item.golden_sql is None:
        return {
            **base,
            "status": "declined",
            "answer": f"Can't answer from this data. {item.notes}".strip(),
            "sql": None,
            "result": None,
            "definitions": [],
        }
    checked = validate_sql(item.golden_sql, set(db.describe_schema()), db.sql_dialect())
    table = db.run_query(checked.sql)
    layer = load_semantic_layer()
    definitions = [
        {"label": m.label, "definition": m.definition, "formula": m.formula}
        for m in layer.metrics
        if f"marts.{m.model}" in checked.tables
    ]
    return {
        **base,
        "status": "answered",
        "answer": _headline(table),
        "sql": item.golden_sql.strip(),
        "result": json.loads(table.to_json(orient="split", index=False, date_format="iso")),
        "definitions": definitions,
    }
