"""Data Readiness page: the report plus the key data-quality charts (computed live)."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from app.common import COLOR_SINGLE, page_header, read_doc
from oncoquery import config, readiness


@st.cache_data(show_spinner=False)
def checks_and_waits() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    con = readiness.connect(str(config.DUCKDB_PATH))
    checks = readiness.run_checks(con).drop(columns=["offending_ids"])
    profile = pd.concat(
        [readiness.profile_table(con, t) for t in ("infusion_appointments", "pharmacy_orders")]
    )
    waits = con.execute(
        "select date_diff('minute', check_in_time, chair_start_time) as wait_minutes "
        "from raw.infusion_appointments where status = 'completed' and check_in_time is not null"
    ).df()
    con.close()
    return checks, profile, waits


page_header(
    "Data readiness",
    "Is the data fit to answer questions?",
    "Every raw table was profiled and checked before the assistant was built. These charts "
    "come from the raw (uncleaned) data; the cleaned tables fix each issue.",
)

checks, profile, waits = checks_and_waits()
found = checks[(checks["rows_affected"] > 0) & (checks["severity"] == "blocker")].copy()
# Short labels keep the chart readable on a phone; the full title is in the hover.
SHORT = {
    "order_exact_duplicate_rows": "Duplicate orders",
    "appt_completed_missing_check_in": "Missing check-in",
    "appt_unknown_clinic_name": "Unknown clinic name",
    "appt_check_in_after_chair_start": "Check-in after chair",
    "appt_undefined_status": "Undefined status",
}
found["label"] = found["key"].map(SHORT).fillna(found["title"])

c1, c2, c3 = st.columns(3)
c1.metric("Rule checks run", len(checks), border=True)
c2.metric("Blocking issues found", len(found), border=True)
c3.metric("Rows affected", f"{int(found['rows_affected'].sum()):,}", border=True)

st.subheader("Blocking issues")
fig = px.bar(
    found.sort_values("rows_affected"),
    x="rows_affected",
    y="label",
    orientation="h",
    color_discrete_sequence=[COLOR_SINGLE],
    hover_data={"title": True, "table": True, "affects": True, "label": False},
    text="rows_affected",
)
fig.update_traces(textposition="outside", cliponaxis=False)
fig.update_layout(
    xaxis_title="Rows affected", yaxis_title=None, margin=dict(t=10, b=10), bargap=0.45
)
st.plotly_chart(fig, width="stretch")

st.subheader("Impossible wait times")
st.caption(
    "Minutes from check-in to chair start. Bars left of the dashed line are impossible: "
    "check-in was recorded after the patient was already in the chair. Axis clipped at "
    "180 minutes."
)
fig = px.histogram(waits, x="wait_minutes", nbins=80, color_discrete_sequence=[COLOR_SINGLE])
fig.add_vline(x=0, line_dash="dash", line_color="#666666")
fig.update_layout(
    xaxis_title="Check-in to chair start (minutes)",
    yaxis_title="Visits",
    margin=dict(t=10, b=10),
    bargap=0.05,
    xaxis_range=[-60, 180],
)
st.plotly_chart(fig, width="stretch")

with st.expander("All rule checks"):
    st.dataframe(
        checks[["severity", "title", "table", "rows_affected", "pct_of_table", "affects"]],
        hide_index=True,
        width="stretch",
    )
with st.expander("Missing values in the operations tables"):
    st.dataframe(
        profile[profile["nulls"] > 0][["table", "column", "nulls", "null_pct"]],
        hide_index=True,
    )

st.subheader("Full report")
with st.container(border=True):
    st.markdown(read_doc("data_readiness_report.md"))
