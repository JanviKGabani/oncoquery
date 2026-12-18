"""OncoQuery Streamlit app entry point.

Run from the repo root:  streamlit run app/Home.py
"""

import sys
from pathlib import Path

import streamlit as st

# Make `oncoquery` and `app` importable when Streamlit runs this file directly.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

st.set_page_config(page_title="OncoQuery", page_icon=":material/local_hospital:", layout="wide")

pages = [
    st.Page("pages/ask.py", title="Ask", icon=":material/chat:", default=True),
    st.Page("pages/evaluation.py", title="Evaluation", icon=":material/fact_check:"),
    st.Page("pages/readiness.py", title="Data Readiness", icon=":material/rule:"),
    st.Page("pages/how_to_use.py", title="How to use", icon=":material/help:"),
    st.Page("pages/about.py", title="About", icon=":material/info:"),
]
st.navigation(pages).run()
