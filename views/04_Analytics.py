import os

import streamlit as st

import meetup  # noqa: F401

os.environ["DEP_PAGE"] = "analytics"
st.session_state["DEP_PAGE"] = "analytics"

meetup.main()
