"""How to use page: the user guide for clinic managers."""

import streamlit as st

from app.common import read_doc

st.title("How to use OncoQuery")
st.markdown(read_doc("user_guide.md"))
