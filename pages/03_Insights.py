import os

import streamlit as st

import meetup  # noqa: F401

os.environ["DEP_PAGE"] = "insights"
st.session_state["DEP_PAGE"] = "insights"

meetup.main()
