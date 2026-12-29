"""Google sign-in returns people to the page where they pressed "Sign in".

Streamlit always lands them on the home page, so the page leaves a short-lived
cookie naming itself and the home page follows it once.
"""

from datetime import UTC, datetime, timedelta

import pytest
from pages_harness import event, run_page

from dep_events_hub import app as dashboard

# The app starts from streamlit_app.py, which shows Home; page paths resolve from there.
HOME = "streamlit_app.py"


@pytest.fixture
def site(offline_dashboard, monkeypatch):
    past = event("100", "Last Meetup", datetime.now(UTC) - timedelta(days=30))
    offline_dashboard(upcoming=[], past=[past])
    monkeypatch.setattr(dashboard, "_oidc_configured", lambda: True)
    monkeypatch.setattr(dashboard, "current_rater_key", lambda: None)
    scripts: list[str] = []
    # AppTest runs no JavaScript, so record the cookie scripts. Still call the real
    # st.iframe: it rejects some arguments (height=0), which a stub would hide.
    real_iframe = dashboard.st.iframe

    def record_iframe(src, **kwargs):
        scripts.append(src)
        return real_iframe(src, **kwargs)

    monkeypatch.setattr(dashboard.st, "iframe", record_iframe)
    state = {"signed_in": False, "cookie": None}
    monkeypatch.setattr(dashboard, "_signed_in", lambda: state["signed_in"])
    monkeypatch.setattr(dashboard, "_sign_in_return_cookie", lambda: state["cookie"])
    return state, scripts


def cookie_scripts(scripts, value):
    return [s for s in scripts if f"{dashboard.SIGN_IN_RETURN_COOKIE}={value};" in s]


def test_feedback_sign_in_remembers_the_page(site):
    state, scripts = site

    at = run_page("views/03_Feedback.py")

    assert any(button.label == "Sign in with Google to rate" for button in at.button)
    remembered = cookie_scripts(scripts, "feedback")
    assert remembered and "Max-Age=600" in remembered[0]


@pytest.mark.parametrize("page", ["feedback", "admin", "events", "calendar"])
def test_home_sends_a_signed_in_visitor_back(site, page):
    state, _ = site
    state.update(signed_in=True, cookie=page)

    at = run_page(HOME)

    assert at.session_state["DEP_PAGE"] == page


def test_home_follows_the_cookie_only_once_per_session(site):
    state, _ = site
    state.update(signed_in=True, cookie="feedback")
    at = run_page(HOME)
    assert at.session_state["DEP_PAGE"] == "feedback"

    at.switch_page("views/00_Home.py").run()

    assert at.session_state["DEP_PAGE"] == "home"


@pytest.mark.parametrize(
    ("signed_in", "cookie"),
    [(False, "feedback"), (True, None), (True, "insights"), (True, "https://example.test")],
)
def test_home_stays_put_otherwise(site, signed_in, cookie):
    state, _ = site
    state.update(signed_in=signed_in, cookie=cookie)

    at = run_page(HOME)

    assert at.session_state["DEP_PAGE"] == "home"


def test_cookie_is_cleared_after_arriving(site):
    state, scripts = site
    state.update(signed_in=True, cookie="feedback")

    run_page("views/03_Feedback.py")

    cleared = cookie_scripts(scripts, "")
    assert cleared and "Max-Age=0" in cleared[0]


def test_booking_sign_in_remembers_the_chosen_date(site):
    _, scripts = site
    day = (datetime.now(UTC) + timedelta(days=45)).date().isoformat()

    run_page("views/02_Booking_Calendar.py", {"book": day})

    assert cookie_scripts(scripts, f"calendar.{day}")


def test_home_reopens_the_booking_form_on_the_chosen_date(site, monkeypatch):
    state, _ = site
    day = (datetime.now(UTC) + timedelta(days=45)).date().isoformat()
    state.update(signed_in=True, cookie=f"calendar.{day}")
    booker = {"key": "k", "email": "speaker@example.test", "name": "Ana Cruz"}
    monkeypatch.setattr(dashboard, "current_booker", lambda: booker)

    at = run_page(HOME)

    assert at.session_state["DEP_PAGE"] == "calendar"
    assert at.query_params["book"] == day
    assert any(button.label == "Submit booking request" for button in at.button)


@pytest.mark.parametrize("extra", ["", "x", "2027-13-45", '";alert(1)//'])
def test_home_ignores_a_date_that_is_not_valid(site, extra):
    state, _ = site
    state.update(signed_in=True, cookie=f"calendar.{extra}")

    at = run_page(HOME)

    assert at.session_state["DEP_PAGE"] == "calendar"
    assert "book" not in at.query_params


def test_text_in_the_page_address_never_reaches_the_cookie_script(site):
    _, scripts = site

    run_page("views/02_Booking_Calendar.py", {"book": '";alert(1)//'})

    assert not any("alert(1)" in script for script in scripts)
