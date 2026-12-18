"""Evaluation page: every number here is read from evals/results/*.csv."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from app.common import COLOR_NO_SEMANTIC, COLOR_SEMANTIC, synthetic_notice
from oncoquery import evals

CONFIG_LABELS = {"semantic": "With definitions", "no_semantic": "Without definitions"}
CONFIG_COLORS = {
    CONFIG_LABELS["semantic"]: COLOR_SEMANTIC,
    CONFIG_LABELS["no_semantic"]: COLOR_NO_SEMANTIC,
}
CATEGORY_LABELS = {
    "simple_lookup": "Simple lookup",
    "aggregation": "Aggregation",
    "time_filter": "Time filter",
    "join": "Join",
    "ambiguous_term": "Ambiguous term",
    "unanswerable": "Unanswerable",
}


@st.cache_data(ttl=300, show_spinner=False)
def load_runs() -> dict[str, list[pd.DataFrame]]:
    """All saved runs per config, oldest first."""
    return {name: [pd.read_csv(p) for p in evals.list_runs(name)] for name in evals.CONFIGS}


def pct(x: float | None) -> str:
    return "—" if x is None or pd.isna(x) else f"{x:.0%}"


st.title("Evaluation")
synthetic_notice()
st.write(
    "A fixed set of 50 questions with hand-checked answers measures when the assistant "
    "can be trusted. Each question runs twice: **with** the documented metric definitions "
    "in the prompt and **without** them (table names only)."
)

questions = evals.load_questions()
runs = load_runs()
latest = {name: r[-1] for name, r in runs.items() if r}

if not latest:
    st.info(
        "**No evaluation run has been saved yet**, so there are no accuracy numbers to "
        "show. Results appear here after the suite is run (notebook 03 or "
        "`python -m oncoquery.evals run`).",
        icon=":material/hourglass_empty:",
    )
    counts = pd.Series([q.category for q in questions]).map(CATEGORY_LABELS).value_counts()
    st.subheader("The test set")
    st.dataframe(
        counts.rename_axis("Category").reset_index(name="Questions"),
        hide_index=True,
    )
    st.stop()

summaries = {name: evals.summarize(run) for name, run in latest.items()}

# ---- headline tiles
st.subheader("Latest run")
cols = st.columns(len(summaries))
for col, (name, s) in zip(cols, summaries.items(), strict=True):
    with col:
        st.markdown(f"**{CONFIG_LABELS[name]}**")
        st.metric("Accuracy", pct(s["accuracy"]), help="Questions passed, out of 50.")
        st.metric(
            "Accuracy of unflagged answers",
            pct(s["confident_accuracy"]),
            help="Of the answers shown without a 'Needs review' flag, how many were correct.",
        )
        st.metric("Flagged for review", pct(s["flag_rate"]))
        st.caption(f"Run {s['run_id']} · {s['model']}")

# ---- by category
st.subheader("Accuracy by question type")
by_cat = pd.DataFrame(
    [
        {"Category": CATEGORY_LABELS.get(c, c), "Config": CONFIG_LABELS[n], "Accuracy": v}
        for n, s in summaries.items()
        for c, v in s["by_category"].items()
    ]
)
fig = px.bar(
    by_cat,
    x="Category",
    y="Accuracy",
    color="Config",
    barmode="group",
    color_discrete_map=CONFIG_COLORS,
    range_y=[0, 1],
)
fig.update_traces(hovertemplate="%{x}<br>%{fullData.name}: %{y:.0%}<extra></extra>")
fig.update_layout(
    yaxis_tickformat=".0%",
    yaxis_title=None,
    xaxis_title=None,
    legend_title_text="",
    legend=dict(orientation="h", y=1.1),
    bargap=0.3,
    bargroupgap=0.08,
    margin=dict(t=30, b=10),
)
st.plotly_chart(fig, width="stretch")
with st.expander("Table view"):
    st.dataframe(
        by_cat.pivot(index="Category", columns="Config", values="Accuracy").style.format("{:.0%}")
    )

# ---- failures
st.subheader("Why answers failed")
fail_rows = [
    {"Failure": f.replace("_", " "), "Config": CONFIG_LABELS[n], "Questions": int(c)}
    for n, s in summaries.items()
    for f, c in s["failures"].items()
]
if fail_rows:
    fails = pd.DataFrame(fail_rows)
    fig = px.bar(
        fails,
        y="Failure",
        x="Questions",
        color="Config",
        barmode="group",
        orientation="h",
        color_discrete_map=CONFIG_COLORS,
    )
    fig.update_layout(
        yaxis_title=None,
        legend_title_text="",
        legend=dict(orientation="h", y=1.15),
        margin=dict(t=30, b=10),
    )
    st.plotly_chart(fig, width="stretch")
    st.caption("Failure types are assigned by simple rules and reviewed by hand.")
else:
    st.write("No failures in the latest runs.")

# ---- ablation diff
if len(latest) == 2:
    st.subheader("What the definitions changed")
    diff = evals.compare_runs(latest["no_semantic"], latest["semantic"])
    diff["change"] = diff["change"].map(
        {"newly_passing": "Fixed by definitions", "newly_failing": "Broken by definitions"}
    )
    if diff.empty:
        st.write("Both configurations passed and failed the same questions.")
    else:
        st.dataframe(diff, hide_index=True, width="stretch")

# ---- regression
st.subheader("Regression check")
for name, history in runs.items():
    if len(history) < 2:
        st.caption(f"{CONFIG_LABELS[name]}: only one run so far; nothing to compare.")
        continue
    report = evals.compare_runs(history[-2], history[-1])
    newly_failing = report[report["change"] == "newly_failing"]
    st.markdown(
        f"**{CONFIG_LABELS[name]}** — {len(newly_failing)} newly failing since the " "previous run"
    )
    if not newly_failing.empty:
        st.dataframe(newly_failing, hide_index=True, width="stretch")

# ---- details
with st.expander("Every question in the latest runs"):
    for name, run in latest.items():
        st.markdown(f"**{CONFIG_LABELS[name]}**")
        st.dataframe(
            run[
                [
                    "question_id",
                    "category",
                    "question",
                    "passed",
                    "status",
                    "failure_category",
                    "generated_sql",
                ]
            ],
            hide_index=True,
            width="stretch",
        )
