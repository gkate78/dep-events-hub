from datetime import UTC, datetime, timedelta

from pages_harness import event, page_text, run_page
from streamlit.testing.v1 import AppTest

# URL paths the page files had before the top navigation; links to them
# (e.g. /Booking_Calendar?book=...) must keep working.
FILE_PAGE_URLS = {
    "Meetup_Events",
    "KPI_Overview",
    "Insights",
    "Analytics",
    "Speakers",
    "Feedback",
    "Booking_Calendar",
    "Admin",
}


def _record_pages():
    import streamlit as st

    import meetup

    st.session_state["pages"] = [(page.title, page.url_path) for page in meetup.site_pages()]


def test_file_pages_keep_their_url_paths(offline_dashboard):
    at = AppTest.from_function(_record_pages)
    at.run()

    assert not at.exception, [item.value for item in at.exception]
    pages = dict(at.session_state["pages"])
    assert pages.pop("Home") == ""
    assert set(pages.values()) == FILE_PAGE_URLS


def test_home_runs_under_top_navigation_with_dep_header(offline_dashboard):
    now = datetime.now(UTC)
    offline_dashboard(
        upcoming=[event("900", "Upcoming Meetup", now + timedelta(days=10))],
        past=[event("100", "Recent Meetup", now - timedelta(days=30), **{"No. of Attendees": 40})],
    )

    at = run_page("meetup.py")

    text = page_text(at)
    assert ("DEP Events Hub", "", "") in _header_links(at)
    assert "Meetups, speaker bookings, feedback and community insights" in text
    assert 'class="header-logo"' in text
    assert at.session_state["DEP_PAGE"] == "home"


def test_navigation_opens_the_booking_calendar(offline_dashboard):
    now = datetime.now(UTC)
    offline_dashboard(
        upcoming=[],
        past=[event("100", "Recent Meetup", now - timedelta(days=30), **{"No. of Attendees": 40})],
    )

    at = run_page("meetup.py")
    at.switch_page("views/07_Booking_Calendar.py").run()

    assert not at.exception, [item.value for item in at.exception]
    assert at.session_state["DEP_PAGE"] == "calendar"


HEADER_MENU = [
    ("Events", "Meetup_Events"),
    ("Booking Calendar", "Booking_Calendar"),
    ("Feedback", "Feedback"),
    ("KPI Overview", "KPI_Overview"),
    ("Insights", "Insights"),
    ("Analytics", "Analytics"),
    ("Speakers", "Speakers"),
    ("Admin", "Admin"),
]


def _header_links(at):
    return [(link.proto.label, link.proto.page, link.proto.icon) for link in at.get("page_link")]


def test_header_menu_lists_every_page_as_text_links(offline_dashboard):
    now = datetime.now(UTC)
    offline_dashboard(
        upcoming=[],
        past=[event("100", "Recent Meetup", now - timedelta(days=30), **{"No. of Attendees": 40})],
    )

    at = run_page("meetup.py")

    title, *menu = _header_links(at)[: len(HEADER_MENU) + 1]
    # The site title is the link home, so Home is not repeated in the menu.
    assert title[:2] == ("DEP Events Hub", "")
    assert [(label, page) for label, page, _ in menu] == HEADER_MENU
    assert all(icon == "" for _, _, icon in [title, *menu])


def test_pages_run_on_their_own_leave_the_menu_out(offline_dashboard):
    now = datetime.now(UTC)
    offline_dashboard(
        upcoming=[],
        past=[event("100", "Recent Meetup", now - timedelta(days=30), **{"No. of Attendees": 40})],
    )

    at = run_page("views/07_Booking_Calendar.py")

    assert "DEP Events Hub" in page_text(at)
    assert "Events" not in [label for label, _, _ in _header_links(at)]


def test_page_files_are_not_in_a_pages_directory():
    # Streamlit treats a pages/ folder next to the entry script as its old automatic
    # navigation: opening /Booking_Calendar directly then ran the page on its own,
    # with Streamlit's sidebar and without the DEP header menu.
    from pages_harness import ROOT_DIR

    assert not (ROOT_DIR / "pages").exists()
    assert (ROOT_DIR / "views" / "07_Booking_Calendar.py").exists()
