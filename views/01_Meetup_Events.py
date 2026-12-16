import os

import streamlit as st

import meetup  # noqa: F401

os.environ["DEP_PAGE"] = "events"
st.session_state["DEP_PAGE"] = "events"


meetup.main()
