"""Ask page: question in, answer + SQL + definition + review flag out."""

from __future__ import annotations

from typing import Any

import streamlit as st

from app.common import (
    EXAMPLE_QUESTIONS,
    LIVE_CALLS_PER_SESSION,
    answer_to_dict,
    api_key,
    load_demo_answers,
    normalize_question,
    page_header,
    result_frame,
    shared_answer_cache,
)
from oncoquery import config
from oncoquery.assistant import Assistant
from oncoquery.llm import get_client


@st.cache_resource(show_spinner=False)
def get_assistant(use_semantic_layer: bool, key: str) -> Assistant:
    return Assistant(use_semantic_layer=use_semantic_layer, client=get_client(key))


def live_calls_left() -> int:
    return LIVE_CALLS_PER_SESSION - st.session_state.get("live_calls", 0)


def get_answer(question: str, use_semantic: bool) -> tuple[dict[str, Any] | None, str]:
    """Return (answer, source). Order: demo cache -> shared cache -> live call."""
    norm = normalize_question(question)
    demo = load_demo_answers().get(norm)
    if demo and use_semantic:
        return demo, "cached example answer"
    cache = shared_answer_cache()
    if (norm, use_semantic) in cache:
        return cache[(norm, use_semantic)], "cached answer (asked before)"

    key = api_key()
    if key is None:
        return None, "Live answers are turned off in this demo (no API key configured)."
    if live_calls_left() <= 0:
        return None, (
            f"You've used all {LIVE_CALLS_PER_SESSION} live questions for this session. "
            "The example questions still work."
        )
    with st.spinner("Writing SQL and querying the data..."):
        ans = get_assistant(use_semantic, key).ask(question)
    st.session_state["live_calls"] = st.session_state.get("live_calls", 0) + 1
    result = answer_to_dict(ans, config.MODEL)
    if ans.status != "error":  # don't cache transient failures (API outage, rate limit)
        cache[(norm, use_semantic)] = result
    return result, "live answer"


STATUS_BADGES = {
    "answered": ("Answered", ":material/check_circle:", "green"),
    "needs_review": ("Needs review", ":material/warning:", "orange"),
    "declined": ("Can't answer from this data", ":material/block:", "gray"),
    "error": ("Something went wrong", ":material/error:", "red"),
}


def show_answer(answer: dict[str, Any], source: str) -> None:
    status = answer["status"]
    label, icon, color = STATUS_BADGES.get(status, STATUS_BADGES["error"])
    with st.container(border=True):
        st.badge(label, icon=icon, color=color)
        if answer.get("answer"):
            st.markdown(f"### {answer['answer']}")
        if status in ("needs_review", "error") and answer.get("review_reasons"):
            heading = "Check before relying on it:" if status == "needs_review" else "Details:"
            st.markdown(heading + "\n" + "\n".join(f"- {r}" for r in answer["review_reasons"]))
        st.caption(f"Source: {source} · model {answer.get('model', '?')}")

        table = result_frame(answer)
        if table is not None and not table.empty:
            st.dataframe(table, hide_index=True, width="stretch")
        if answer.get("sql"):
            with st.expander("Show SQL", icon=":material/code:"):
                st.code(answer["sql"], language="sql")
        if answer.get("definitions"):
            with st.expander("Show definition used", icon=":material/menu_book:"):
                for d in answer["definitions"]:
                    st.markdown(f"**{d['label']}** — {d['definition']}  \n`{d['formula']}`")
        if answer.get("assumptions"):
            with st.expander("Assumptions the assistant made", icon=":material/lightbulb:"):
                st.write(answer["assumptions"])


page_header(
    "Ask",
    "Ask about infusion operations",
    "Type a question in plain English. OncoQuery writes the SQL, runs it read-only, and shows "
    "the definition it used. Answers it isn't sure about are marked <b>Needs review</b>.",
)

key_available = api_key() is not None
demo_answers = load_demo_answers()
if not key_available:
    st.info(
        "This demo runs without live AI calls. The example questions show saved answers "
        "when they exist.",
        icon=":material/info:",
    )


def _pick_example() -> None:
    choice = st.session_state.get("example")
    if choice:
        st.session_state["question"] = choice
        st.session_state["submitted"] = True


st.pills(
    "Try an example",
    EXAMPLE_QUESTIONS,
    key="example",
    on_change=_pick_example,
)

with st.form("ask"):
    question = st.text_input(
        "Your question",
        key="question",
        placeholder="e.g. What was the average infusion wait time last month?",
    )
    with st.expander("Settings"):
        use_semantic = st.toggle(
            "Use documented metric definitions (semantic layer)",
            value=True,
            help="Turn off to see how the assistant does with table names only.",
        )
    if st.form_submit_button("Ask", type="primary", icon=":material/send:"):
        st.session_state["submitted"] = True

if key_available:
    st.caption(f"Live questions left this session: {max(live_calls_left(), 0)}")

if st.session_state.get("submitted") and st.session_state.get("question", "").strip():
    st.session_state["submitted"] = False
    answer, source = get_answer(st.session_state["question"], use_semantic)
    if answer is None:
        if normalize_question(st.session_state["question"]) in demo_answers:
            st.info(source)
        else:
            st.info(
                source + " No saved answer exists for this question yet.",
                icon=":material/info:",
            )
    else:
        show_answer(answer, source)
