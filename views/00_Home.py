import os

import streamlit as st

import meetup  # noqa: F401

os.environ["DEP_PAGE"] = "home"
st.session_state["DEP_PAGE"] = "home"

meetup.main()
