import os

import streamlit as st

import streamlit_app  # noqa: F401

os.environ["DEP_PAGE"] = "insights"
st.session_state["DEP_PAGE"] = "insights"

streamlit_app.main()
