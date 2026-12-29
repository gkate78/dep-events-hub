import os

import streamlit as st

import streamlit_app

os.environ["DEP_PAGE"] = "feedback"
st.session_state["DEP_PAGE"] = "feedback"

streamlit_app.main()
