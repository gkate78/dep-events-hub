import os

import streamlit as st

import streamlit_app  # noqa: F401

os.environ["DEP_PAGE"] = "home"
st.session_state["DEP_PAGE"] = "home"

streamlit_app.main()
