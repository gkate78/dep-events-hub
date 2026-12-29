import os

import streamlit as st

import streamlit_app  # noqa: F401

os.environ["DEP_PAGE"] = "events"
st.session_state["DEP_PAGE"] = "events"


streamlit_app.main()
