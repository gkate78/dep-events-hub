import sqlite3
from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest
from pages_harness import event, page_text, run_page

from meetup_dashboard import app as dashboard

PAGE = "views/07_Booking_Calendar.py"


@pytest.fixture
def open_calendar(offline_dashboard):
    now = datetime.now(UTC)
    past = event("100", "Last Meetup", now - timedelta(days=30), **{"No. of Attendees": 30})
    offline_dashboard(upcoming=[], past=[past])
    return (now + timedelta(days=45)).date().isoformat()


@pytest.fixture
def booking_date(open_calendar, monkeypatch):
    """A moderator, who books for a speaker and types the speaker's email."""
    monkeypatch.setattr(dashboard, "is_moderator_authenticated", lambda: True)
    return open_calendar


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
    at = run_page(PAGE, {"book": booking_date, "utm_source": "newsletter"})
    key = form_key(booking_date)
    at.text_input(key=f"{key}_speaker").input("Test Speaker")
    at.text_input(key=f"{key}_email").input("speaker@example.test")
    at.text_input(key=f"{key}_title").input("Test Talk")

    click(at, "Submit booking request")

    assert saved_bookings() == [("Test Speaker", "Requested")]
    assert "book" not in at.query_params
    # Only ?book= is removed; other query parameters survive.
    assert at.query_params["utm_source"] == ["newsletter"]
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


# --- Google sign-in for speakers ---

SPEAKER = {"key": "speaker-key", "email": "speaker@example.test", "name": "Signed In Speaker"}


@pytest.fixture
def visitor(open_calendar, monkeypatch):
    """A visitor who is not a moderator; set the returned state to sign them in."""
    state = {"oidc": True, "booker": None}
    monkeypatch.setattr(dashboard, "is_moderator_authenticated", lambda: False)
    monkeypatch.setattr(dashboard, "_oidc_configured", lambda: state["oidc"])
    monkeypatch.setattr(dashboard, "current_booker", lambda: state["booker"])
    monkeypatch.setattr(dashboard, "current_rater_key", lambda: None)
    monkeypatch.setattr(dashboard.components, "html", lambda *args, **kwargs: None)
    return open_calendar, state


def input_keys(at):
    return {text_input.key for text_input in at.text_input}


def save_pending(count, key=SPEAKER["key"], status="Requested", days_ahead=60):
    for number in range(count):
        dashboard.save_event_booking(
            dashboard.EVENT_BOOKINGS_PATH,
            {
                "requested_datetime": (
                    datetime.now(UTC) + timedelta(days=days_ahead + number)
                ).isoformat(),
                "speaker_name": f"Earlier {number}",
                "email": SPEAKER["email"],
                "talk_title": "Earlier talk",
                "status": status,
                "requester_key": key,
            },
        )


def test_signed_out_visitor_is_asked_to_sign_in(visitor):
    day, _ = visitor

    at = run_page(PAGE, {"book": day})

    assert any(button.label == "Sign in with Google to book" for button in at.button)
    assert f"{form_key(day)}_speaker" not in input_keys(at)
    assert not any(button.label == "Submit booking request" for button in at.button)


def test_booking_explains_when_sign_in_is_not_set_up(visitor):
    day, state = visitor
    state["oidc"] = False

    at = run_page(PAGE, {"book": day})

    assert any("needs Google sign-in" in info.value for info in at.info)
    assert not any(button.label == "Submit booking request" for button in at.button)


def test_signed_in_speaker_books_with_their_google_email(visitor):
    day, state = visitor
    state["booker"] = SPEAKER
    at = run_page(PAGE, {"book": day})
    key = form_key(day)

    assert at.text_input(key=f"{key}_speaker").value == "Signed In Speaker"
    assert at.text_input(key=f"{key}_google_email").disabled
    assert f"{key}_email" not in input_keys(at)
    at.text_input(key=f"{key}_title").input("Test Talk")
    click(at, "Submit booking request")

    with sqlite3.connect(dashboard.EVENT_BOOKINGS_PATH) as conn:
        rows = conn.execute(
            "SELECT speaker_name, email, status, requester_key FROM event_bookings"
        ).fetchall()
    assert rows == [("Signed In Speaker", "speaker@example.test", "Requested", "speaker-key")]


def test_speaker_with_three_pending_requests_must_wait(visitor):
    day, state = visitor
    state["booker"] = SPEAKER
    save_pending(dashboard.MAX_PENDING_BOOKINGS)

    at = run_page(PAGE, {"book": day})

    assert any("3 booking requests waiting for review" in info.value for info in at.info)
    assert not any(button.label == "Submit booking request" for button in at.button)


@pytest.mark.parametrize(
    ("key", "status", "days_ahead"),
    [
        ("someone-else", "Requested", 60),
        ("speaker-key", "Approved", 60),
        ("speaker-key", "Requested", -60),
    ],
)
def test_other_requests_do_not_count_towards_the_limit(visitor, key, status, days_ahead):
    day, state = visitor
    state["booker"] = SPEAKER
    save_pending(dashboard.MAX_PENDING_BOOKINGS, key=key, status=status, days_ahead=days_ahead)

    at = run_page(PAGE, {"book": day})

    assert any(button.label == "Submit booking request" for button in at.button)


# --- Booking emails ---


@pytest.fixture
def sent_emails(monkeypatch):
    sent = []
    monkeypatch.setattr(dashboard, "send_booking_emails", lambda emails: sent.extend(emails))
    monkeypatch.setattr(dashboard, "MODERATOR_EMAILS", frozenset({"mod@example.test"}))
    monkeypatch.setattr(dashboard, "APP_URL", "https://hub.example.test")
    return sent


def test_a_new_booking_emails_moderators_and_the_speaker(visitor, sent_emails):
    day, state = visitor
    state["booker"] = SPEAKER
    at = run_page(PAGE, {"book": day})
    at.text_input(key=f"{form_key(day)}_title").input("Test Talk")

    click(at, "Submit booking request")

    assert [email.to for email in sent_emails] == [("mod@example.test",), (SPEAKER["email"],)]
    assert "https://hub.example.test/Admin" in sent_emails[0].body
    assert sent_emails[0].reply_to == SPEAKER["email"]


def test_a_rejected_booking_sends_no_email(booking_date, sent_emails):
    at = run_page(PAGE, {"book": booking_date})
    key = form_key(booking_date)
    at.text_input(key=f"{key}_speaker").input("Test Speaker")
    at.text_input(key=f"{key}_email").input("not-an-email")
    at.text_input(key=f"{key}_title").input("Test Talk")

    click(at, "Submit booking request")

    assert sent_emails == []
