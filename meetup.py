import os
import sys

import streamlit as st

ROOT_DIR = os.path.abspath(os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT_DIR, "src"))

from meetup_dashboard.app import main  # noqa: E402,F401
from meetup_dashboard.navigation import HOME, NAV_ENABLED_KEY, all_pages  # noqa: E402

LOGO_PATH = os.path.join(ROOT_DIR, "assets", "dep_logo.png")


def site_pages() -> list[st.Page]:
    # File pages keep their file-derived URLs (e.g. /Booking_Calendar), so old links
    # still work; Home is the default page, served at /.
    return [
        st.Page(os.path.join(ROOT_DIR, page.path), title=page.title, default=page == HOME)
        for page in all_pages()
    ]


if __name__ == "__main__":
    st.set_page_config(page_title="DEP Events Hub", page_icon=LOGO_PATH, layout="wide")
    # The header draws its own menu in line with the title (see app.render_header_nav).
    navigation = st.navigation(site_pages(), position="hidden")
    st.session_state[NAV_ENABLED_KEY] = True
    navigation.run()
