"""Organisations sign in with Google to offer to sponsor an event; moderators see the requests."""

from datetime import UTC, datetime, timedelta

import pytest
from pages_harness import event, run_page

from meetup_dashboard import app as dashboard
from meetup_dashboard import sponsors

PAGE = "views/09_Sponsor.py"
ADMIN = "views/08_Admin.py"
SPONSOR = {"key": "sponsor-key", "email": "juan@example.test", "name": "Juan Dela Cruz"}
key = dashboard.sponsor_field_key


@pytest.fixture
def visitor(offline_dashboard, monkeypatch):
    """A visitor who isn't signed in; set state["sponsor"] to sign them in."""
    now = datetime.now(UTC)
    offline_dashboard(
        upcoming=[
            event("301", "Open Track Meetup", now + timedelta(days=40)),
            event("300", "DataMasters Episode 15", now + timedelta(days=10)),
        ],
        past=[event("100", "Recent Meetup", now - timedelta(days=30))],
    )
    state = {"oidc": True, "sponsor": None}
    monkeypatch.setattr(dashboard, "_oidc_configured", lambda: state["oidc"])
    monkeypatch.setattr(dashboard, "current_booker", lambda: state["sponsor"])
    monkeypatch.setattr(dashboard, "is_moderator_authenticated", lambda: False)
    monkeypatch.setattr(dashboard.components, "html", lambda *args, **kwargs: None)
    return state


@pytest.fixture
def sent_emails(monkeypatch):
    sent = []
    monkeypatch.setattr(dashboard, "send_booking_emails", lambda emails: sent.extend(emails))
    monkeypatch.setattr(dashboard, "MODERATOR_EMAILS", frozenset({"mod@example.test"}))
    monkeypatch.setattr(dashboard, "APP_URL", "https://hub.example.test")
    return sent


def saved_requests():
    return sponsors.load_sponsor_requests(dashboard.EVENT_BOOKINGS_PATH)


def fill_and_send(at, organisation="Acme Data", offers=("Venue",), message="", event_label=None):
    if event_label:
        at.selectbox(key=key("event")).select(event_label)
    at.text_input(key=key("organisation")).input(organisation)
    at.multiselect(key=key("offers")).set_value(list(offers))
    at.text_area(key=key("message")).input(message)
    next(b for b in at.button if b.label == "Send sponsor request").click().run()
    assert not at.exception, [item.value for item in at.exception]
    return at


def test_signed_out_visitor_is_asked_to_sign_in(visitor):
    at = run_page(PAGE)

    assert "Sponsor an event" in [header.value for header in at.subheader]
    assert any(button.label == "Sign in with Google to sponsor" for button in at.button)
    assert not any(button.label == "Send sponsor request" for button in at.button)


def test_page_explains_when_sign_in_is_not_set_up(visitor):
    visitor["oidc"] = False

    at = run_page(PAGE)

    assert any("need Google sign-in" in info.value for info in at.info)
    assert not any(button.label == "Send sponsor request" for button in at.button)


def test_events_are_listed_soonest_first_after_any_event(visitor):
    visitor["sponsor"] = SPONSOR

    at = run_page(PAGE)

    options = at.selectbox(key=key("event")).options
    assert options[0] == "Any upcoming event"
    assert [option.split(" (")[0] for option in options[1:]] == [
        "DataMasters Episode 15",
        "Open Track Meetup",
    ]
    assert at.text_input(key=key("contact")).value == "Juan Dela Cruz"
    assert at.text_input(key=key("google_email")).value == "juan@example.test"


def test_a_signed_in_sponsor_sends_a_request(visitor, sent_emails):
    visitor["sponsor"] = SPONSOR
    at = run_page(PAGE)
    label = at.selectbox(key=key("event")).options[1]

    fill_and_send(
        at, offers=("Venue", "Food and drinks"), message="Up to 60 people.", event_label=label
    )

    rows = saved_requests()
    assert len(rows) == 1
    row = rows.iloc[0]
    assert (row["event_id"], row["event_title"]) == ("300", "DataMasters Episode 15")
    assert row["email"] == "juan@example.test"
    assert row["requester_key"] == "sponsor-key"
    assert row["offers"] == "Venue; Food and drinks"
    assert any("sponsor request was sent" in item.value for item in at.success)
    # The next form has new, empty fields, so sending twice doesn't repeat the request.
    assert at.text_input(key=key("organisation", 1)).value == ""
    assert at.multiselect(key=key("offers", 1)).value == []
    assert at.text_input(key=key("contact", 1)).value == "Juan Dela Cruz"
    assert [email.to for email in sent_emails] == [("mod@example.test",), ("juan@example.test",)]
    assert "https://hub.example.test/Admin" in sent_emails[0].body


def test_an_incomplete_request_is_not_saved(visitor, sent_emails):
    visitor["sponsor"] = SPONSOR
    at = run_page(PAGE)

    fill_and_send(at, organisation="", offers=())

    assert saved_requests().empty
    warnings = [item.value for item in at.warning]
    assert "Enter your organisation's name." in warnings
    assert "Choose what you can offer, or describe it in the message." in warnings
    assert sent_emails == []


def test_a_sponsor_with_three_new_requests_must_wait(visitor):
    visitor["sponsor"] = SPONSOR
    for _ in range(sponsors.MAX_PENDING_SPONSOR_REQUESTS):
        sponsors.save_sponsor_request(
            dashboard.EVENT_BOOKINGS_PATH,
            {
                "organisation": "Acme Data",
                "contact_name": "Juan",
                "email": SPONSOR["email"],
                "offers": ["Swag"],
                "requester_key": SPONSOR["key"],
            },
        )

    at = run_page(PAGE)

    assert any("3 sponsor requests waiting for a reply" in info.value for info in at.info)
    assert not any(button.label == "Send sponsor request" for button in at.button)


def test_moderators_see_and_update_sponsor_requests(offline_dashboard, monkeypatch):
    offline_dashboard(upcoming=[], past=[])
    monkeypatch.setattr(dashboard, "ADMIN_PASSWORD", "correct-horse-battery")
    request_id = sponsors.save_sponsor_request(
        dashboard.EVENT_BOOKINGS_PATH,
        {
            "organisation": "Acme Data",
            "contact_name": "Juan Dela Cruz",
            "email": "juan@example.test",
            "offers": ["Venue"],
            "message": "Up to 60 people.",
        },
    )

    at = run_page(ADMIN)
    at.text_input(key="admin_password_input").input("correct-horse-battery")
    at.button(key="admin_sign_in").click().run()

    assert "Sponsor requests" in [header.value for header in at.subheader]
    assert "Acme Data — Any upcoming event [New]" in [e.label for e in at.expander]
    assert "Up to 60 people." in [text.value for text in at.text]

    at.selectbox(key=f"admin_sponsor_status_{request_id}").select("Contacted")
    next(b for b in at.button if b.label == "Save sponsor updates").click().run()

    assert not at.exception, [item.value for item in at.exception]
    row = saved_requests().iloc[0]
    assert row["status"] == "Contacted"
    assert row["updated_by"] == "shared password"
