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

from oncoquery import config
from oncoquery.assistant import Answer

ROOT = config.ROOT
DEMO_ANSWERS_PATH = ROOT / "app" / "demo_answers.json"
LIVE_CALLS_PER_SESSION = 10

# Two series colors (validated categorical slots 1 and 2): with vs without definitions.
COLOR_SEMANTIC = "#257de0"
COLOR_NO_SEMANTIC = "#f47230"
COLOR_SINGLE = "#257de0"

EXAMPLE_QUESTIONS = [
    "What was the no-show rate last month?",
    "What was the average infusion wait time last month?",
    "Which clinic has the highest no-show rate overall?",
    "What was chair utilization for each clinic last quarter?",
    "How many new oncology patients were diagnosed in 2026 so far?",
    "What is the patient satisfaction score at North Shore Infusion?",
]


def synthetic_notice() -> None:
    """The banner every page shows."""
    st.caption(
        "All data in OncoQuery is **synthetic** (Synthea patients plus simulated clinic "
        "operations). No real patient data is used."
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
