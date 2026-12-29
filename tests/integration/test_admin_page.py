from datetime import UTC, datetime, timedelta

import pytest
from pages_harness import event, page_text, run_page

from dep_events_hub import app as dashboard

PAGE = "views/06_Admin.py"
PASSWORD = "correct-horse-battery"


@pytest.fixture
def dashboard_data(offline_dashboard):
    now = datetime.now(UTC)
    offline_dashboard(
        upcoming=[],
        past=[event("100", "Recent Meetup", now - timedelta(days=30), **{"No. of Attendees": 40})],
    )


def test_pages_render_nothing_in_the_sidebar(dashboard_data):
    # Moderator sign-in moved from the sidebar to the Admin page.
    for page in ("streamlit_app.py", PAGE):
        at = run_page(page)
        assert len(at.sidebar.children) == 0, page


def test_admin_page_says_when_moderator_access_is_not_configured(dashboard_data, monkeypatch):
    monkeypatch.setattr(dashboard, "ADMIN_PASSWORD", "")

    at = run_page(PAGE)

    assert "Moderator access" in [header.value for header in at.subheader]
    assert any("Moderator access is not configured" in info.value for info in at.info)
    assert "Moderator dashboard" not in [header.value for header in at.subheader]


def test_moderator_signs_in_with_password_on_the_admin_page(dashboard_data, monkeypatch):
    monkeypatch.setattr(dashboard, "ADMIN_PASSWORD", PASSWORD)

    at = run_page(PAGE)
    assert "Sign in as a moderator to manage booking and sponsor requests." in page_text(at)

    at.text_input(key="admin_password_input").input(PASSWORD)
    at.button(key="admin_sign_in").click().run()

    assert not at.exception, [item.value for item in at.exception]
    assert any("Moderator signed in" in item.value for item in at.success)
    assert "Moderator dashboard" in [header.value for header in at.subheader]


def test_changing_a_status_emails_the_speaker(dashboard_data, monkeypatch):
    sent = []
    monkeypatch.setattr(dashboard, "ADMIN_PASSWORD", PASSWORD)
    monkeypatch.setattr(dashboard, "send_booking_emails", lambda emails: sent.extend(emails))
    for name, email in (("Ana Cruz", "ana@example.test"), ("Ben Reyes", "ben@example.test")):
        dashboard.save_event_booking(
            dashboard.EVENT_BOOKINGS_PATH,
            {
                "requested_datetime": (datetime.now(UTC) + timedelta(days=40)).isoformat(),
                "speaker_name": name,
                "email": email,
                "talk_title": f"{name} talk",
                "status": "Requested",
            },
        )
    at = run_page(PAGE)
    at.text_input(key="admin_password_input").input(PASSWORD)
    at.button(key="admin_sign_in").click().run()
    assert any("Booking emails are" in caption.value for caption in at.caption)

    at.selectbox(key="admin_status_1").select("Approved")
    next(button for button in at.button if button.label == "Save booking updates").click().run()

    assert not at.exception, [item.value for item in at.exception]
    assert [email.to for email in sent if email] == [("ben@example.test",)]
    assert sent[0].subject == "Your speaker request is Approved: Ben Reyes talk"
