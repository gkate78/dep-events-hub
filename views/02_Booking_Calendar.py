import os
import sys

import streamlit as st

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import streamlit_app  # noqa: F401

os.environ["DEP_PAGE"] = "calendar"
st.session_state["DEP_PAGE"] = "calendar"

streamlit_app.main()
