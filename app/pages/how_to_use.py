"""How to use page: the user guide for clinic managers."""

import streamlit as st

from app.common import page_header, read_doc

page_header(
    "Guide",
    "How to use OncoQuery",
    "A short guide for clinic and operations managers: what to ask, how to read an answer, "
    "and when to double-check.",
)
st.markdown(read_doc("user_guide.md"))
