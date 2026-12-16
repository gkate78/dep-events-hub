import sqlite3
from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest
from pages_harness import event, page_text, run_page

from meetup_dashboard import app as dashboard

PAGE = "views/07_Booking_Calendar.py"


@pytest.fixture
def booking_date(offline_dashboard):
    now = datetime.now(UTC)
    past = event("100", "Last Meetup", now - timedelta(days=30), **{"No. of Attendees": 30})
    offline_dashboard(upcoming=[], past=[past])
    return (now + timedelta(days=45)).date().isoformat()


def form_key(day: str) -> str:
    return f"booking_popup_form_{day}"


def click(at, label):
    next(button for button in at.button if button.label == label).click().run()
    assert not at.exception, [item.value for item in at.exception]


def saved_bookings():
    path = dashboard.EVENT_BOOKINGS_PATH
    with sqlite3.connect(path) as conn:
        return conn.execute("SELECT speaker_name, status FROM event_bookings").fetchall()


def test_booking_date_opens_dialog_without_fallback_warning(booking_date):
    at = run_page(PAGE, {"book": booking_date})

    assert at.text_input(key=f"{form_key(booking_date)}_speaker") is not None
    assert any(button.label == "Cancel" for button in at.button)
    assert "does not support the native popup" not in page_text(at)


def test_submitting_a_booking_saves_it_and_closes_the_dialog(booking_date):
    at = run_page(PAGE, {"book": booking_date})
    key = form_key(booking_date)
    at.text_input(key=f"{key}_speaker").input("Test Speaker")
    at.text_input(key=f"{key}_email").input("speaker@example.test")
    at.text_input(key=f"{key}_title").input("Test Talk")

    click(at, "Submit booking request")

    assert saved_bookings() == [("Test Speaker", "Requested")]
    assert "book" not in at.query_params
    assert at.query_params["vw"] == ["1200"]
    # The booking section shows this only when no date is selected, that is
    # when it no longer opens the dialog. (AppTest keeps the closed dialog's
    # widgets in its element tree, so their absence can't be asserted.)
    assert "Booking request saved." in [success.value for success in at.success]
    assert "cal_modal_date" not in at.session_state


def test_cancel_closes_the_dialog_without_saving(booking_date):
    at = run_page(PAGE, {"book": booking_date})

    click(at, "Cancel")

    assert "book" not in at.query_params
    assert "cal_modal_date" not in at.session_state
    assert "Tap the underlined date to request a speaker slot." in [i.value for i in at.info]
    assert not dashboard.os.path.exists(dashboard.EVENT_BOOKINGS_PATH) or saved_bookings() == []


def test_invalid_submission_keeps_the_dialog_open_with_entered_values(booking_date):
    at = run_page(PAGE, {"book": booking_date})
    key = form_key(booking_date)
    at.text_input(key=f"{key}_speaker").input("Test Speaker")
    at.text_input(key=f"{key}_email").input("not-an-email")
    at.text_input(key=f"{key}_title").input("Test Talk")

    click(at, "Submit booking request")

    assert "Please enter a valid email address." in [w.value for w in at.warning]
    assert at.text_input(key=f"{key}_speaker").value == "Test Speaker"
    assert at.query_params["book"] == [booking_date]


def test_calendar_comes_first_with_booking_beside_it(booking_date):
    at = run_page(PAGE)

    # Nothing but the heading and one row of controls sits above the grid.
    assert "Compact mobile view" not in [toggle.label for toggle in at.toggle]
    assert [box.label for box in at.selectbox] == ["Month"]
    this_month = pd.Timestamp.now(tz=dashboard.DEP_EVENT_TZ).strftime("%Y-%m")
    assert at.selectbox(key="calendar_month").value == this_month
    assert at.segmented_control(key="calendar_view").value == "Month Grid"
    assert "calendar-table" in page_text(at)
    assert "Request a speaker slot" in page_text(at)
    assert "Tap the underlined date to request a speaker slot." in [i.value for i in at.info]


def test_list_view_shows_the_chosen_month(booking_date):
    at = run_page(PAGE)
    last_month = (pd.Timestamp.now(tz=dashboard.DEP_EVENT_TZ) - timedelta(days=30)).strftime(
        "%Y-%m"
    )

    at.selectbox(key="calendar_month").set_value(last_month)
    at.segmented_control(key="calendar_view").set_value("List").run()

    assert not at.exception, [item.value for item in at.exception]
    assert "calendar-table" not in page_text(at)
    assert "Last Meetup" in page_text(at)


def test_list_view_says_when_a_month_has_no_events(booking_date):
    at = run_page(PAGE)
    next_year = (pd.Timestamp.now(tz=dashboard.DEP_EVENT_TZ) + timedelta(days=330)).strftime(
        "%Y-%m"
    )

    at.selectbox(key="calendar_month").set_value(next_year)
    at.segmented_control(key="calendar_view").set_value("List").run()

    assert "No events this month." in [i.value for i in at.info]
