from datetime import UTC, datetime, timedelta

import pytest
from pages_harness import event, run_page

from dep_events_hub import app as dashboard
from dep_events_hub.feedback import load_feedback

PAGE = "views/03_Feedback.py"
key = dashboard.feedback_field_key


@pytest.fixture
def one_past_event(offline_dashboard):
    past = event(
        "100", "Last Meetup", datetime.now(UTC) - timedelta(days=30), **{"No. of Attendees": 30}
    )
    offline_dashboard(upcoming=[], past=[past])


@pytest.fixture
def sign_in(monkeypatch):
    """Simulate Google sign-in being configured, then sign in as ``rater``."""
    monkeypatch.setattr(dashboard, "_oidc_configured", lambda: True)

    def as_rater(rater):
        monkeypatch.setattr(dashboard, "current_rater_key", lambda: rater)

    as_rater(None)
    return as_rater


def submit_rating(at, event_id="100"):
    at.selectbox(key=key("event")).set_value(event_id)
    next(b for b in at.button if b.label == "Submit feedback").click().run()
    assert not at.exception, [item.value for item in at.exception]


def test_rating_is_unavailable_without_sign_in_configured(one_past_event):
    at = run_page(PAGE)

    assert any("needs Google sign-in" in info.value for info in at.info)
    assert not any(button.label == "Submit feedback" for button in at.button)


def test_signed_out_visitor_is_asked_to_sign_in(one_past_event, sign_in):
    at = run_page(PAGE)

    assert any(button.label == "Sign in with Google to rate" for button in at.button)
    assert not any(button.label == "Submit feedback" for button in at.button)


def test_each_person_can_rate_an_event_once(one_past_event, sign_in):
    # Regression: the first rating of an event blocked every other attendee.
    sign_in("rater-a")
    at = run_page(PAGE)
    submit_rating(at)
    assert "Thank you! Your feedback has been recorded." in [s.value for s in at.success]

    sign_in("rater-b")
    submit_rating(run_page(PAGE))

    feedback = load_feedback(dashboard.FEEDBACK_DATA_PATH)
    assert sorted(feedback["rater_key"]) == ["rater-a", "rater-b"]

    sign_in("rater-a")
    at = run_page(PAGE)
    assert not any(button.label == "Submit feedback" for button in at.button)
    assert "You have rated every past event. Thank you!" in [i.value for i in at.info]


@pytest.fixture
def two_past_events(offline_dashboard):
    now = datetime.now(UTC)
    offline_dashboard(
        upcoming=[],
        past=[
            event("100", "Last Meetup", now - timedelta(days=30)),
            event("101", "Earlier Meetup", now - timedelta(days=60)),
        ],
    )


def test_form_is_empty_after_a_rating_is_saved(two_past_events, sign_in):
    # Regression: the comment and stars stayed in the form, ready to go to the next event.
    sign_in("rater-a")
    at = run_page(PAGE)
    at.selectbox(key=key("rating")).select_index(0)
    at.text_area(key=key("comment")).input("Great talk")
    submit_rating(at)

    assert "Thank you! Your feedback has been recorded." in [s.value for s in at.success]
    assert at.text_area(key=key("comment", 1)).value == ""
    assert at.selectbox(key=key("event", 1)).value is None
    assert at.selectbox(key=key("rating", 1)).value == "⭐⭐⭐⭐⭐ (5)"
    feedback = load_feedback(dashboard.FEEDBACK_DATA_PATH)
    assert feedback[["rating", "comment"]].values.tolist() == [[1, "Great talk"]]


def test_comment_is_kept_when_nothing_was_saved(two_past_events, sign_in):
    sign_in("rater-a")
    at = run_page(PAGE)
    at.text_area(key=key("comment")).input("Great talk")
    submit_rating(at, event_id=None)

    assert "Please select an event before submitting feedback." in [w.value for w in at.warning]
    assert at.text_area(key=key("comment")).value == "Great talk"
    assert load_feedback(dashboard.FEEDBACK_DATA_PATH).empty


def test_signed_in_attendee_can_sign_out(one_past_event, sign_in, monkeypatch):
    # Regression: with moderators on password mode, a signed-in attendee had no sign-out.
    signed_out = []
    monkeypatch.setattr(dashboard.st, "logout", lambda: signed_out.append(True))
    sign_in("rater-a")
    at = run_page(PAGE)

    at.button(key="feedback_sign_out").click().run()

    assert not at.exception, [item.value for item in at.exception]
    assert signed_out == [True]


def test_sign_out_stays_after_rating_every_event(one_past_event, sign_in):
    sign_in("rater-a")
    submit_rating(run_page(PAGE))

    at = run_page(PAGE)
    assert "You have rated every past event. Thank you!" in [i.value for i in at.info]
    assert any(button.key == "feedback_sign_out" for button in at.button)
