import os

import streamlit as st

os.environ["DEP_PAGE"] = "insights"
st.session_state["DEP_PAGE"] = "insights"

import streamlit_app  # noqa: E402, F401

streamlit_app.main()
