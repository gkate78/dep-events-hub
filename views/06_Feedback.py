import os

import streamlit as st

import meetup

os.environ["DEP_PAGE"] = "feedback"
st.session_state["DEP_PAGE"] = "feedback"

meetup.main()
