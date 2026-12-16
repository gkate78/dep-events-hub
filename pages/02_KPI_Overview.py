import os

import streamlit as st

import meetup  # noqa: F401

os.environ["DEP_PAGE"] = "kpi"
st.session_state["DEP_PAGE"] = "kpi"

meetup.main()
