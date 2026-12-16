import os

import streamlit as st

os.environ["DEP_PAGE"] = "insights"
st.session_state["DEP_PAGE"] = "insights"

import meetup  # noqa: E402, F401

meetup.main()
