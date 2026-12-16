import os

import streamlit as st

import meetup  # noqa: F401

os.environ["DEP_PAGE"] = "all"
st.session_state["DEP_PAGE"] = "all"

meetup.main()
