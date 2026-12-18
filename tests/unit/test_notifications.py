import pytest

from meetup_dashboard import notifications
from meetup_dashboard.notifications import (
    Email,
    EmailSettings,
    booking_status_email,
    load_email_settings,
    new_booking_emails,
    send_emails,
)

BOOKING = {
    "requested_datetime": "2027-02-10T10:00:00Z",
    "duration_minutes": 60,
    "speaker_name": "Ana Cruz",
    "email": "ana@example.test",
    "talk_title": "Streaming with Kafka",
    "talk_summary": "An intro.",
    "preferred_format": "Online",
    "availability_notes": "",
    "status": "Requested",
}
SMTP = EmailSettings(
    provider="smtp",
    sender="dep@example.test",
    smtp_username="dep@example.test",
    smtp_password="app-password",
)
MAILJET = EmailSettings(
    provider="mailjet",
    sender="events@example.test",
    mailjet_api_key="key",
    mailjet_secret_key="secret",
)


def settings_from(values):
    return load_email_settings(lambda name: values.get(name, ""))


def test_email_is_off_without_credentials():
    assert not settings_from({}).enabled


def test_gmail_app_password_turns_on_smtp_and_sends_from_the_account():
    settings = settings_from({"SMTP_USERNAME": "dep@example.test", "SMTP_PASSWORD": "pw"})

    assert settings.enabled
    assert (settings.provider, settings.sender, settings.smtp_host, settings.smtp_port) == (
        "smtp",
        "dep@example.test",
        "smtp.gmail.com",
        587,
    )


def test_mailjet_keys_take_over_from_smtp_when_set():
    settings = settings_from(
        {
            "SMTP_USERNAME": "dep@example.test",
            "SMTP_PASSWORD": "pw",
            "MAILJET_API_KEY": "key",
            "MAILJET_SECRET_KEY": "secret",
            "EMAIL_FROM": "events@example.test",
        }
    )

    assert (settings.provider, settings.sender) == ("mailjet", "events@example.test")


@pytest.mark.parametrize(
    ("provider", "expected"), [("smtp", "smtp"), ("none", ""), ("mailjet", "")]
)
def test_email_provider_can_be_chosen_explicitly(provider, expected):
    settings = settings_from(
        {"EMAIL_PROVIDER": provider, "SMTP_USERNAME": "dep@example.test", "SMTP_PASSWORD": "pw"}
    )

    # Mailjet without its keys stays off rather than falling back silently.
    assert settings.provider == expected


def test_passwords_are_kept_out_of_the_settings_repr():
    assert "app-password" not in repr(SMTP)
    assert "secret" not in repr(MAILJET)


def test_new_booking_alerts_moderators_and_confirms_with_the_speaker():
    moderator, speaker = new_booking_emails(
        BOOKING, {"b@example.test", "a@example.test"}, "https://hub.example.test/Admin"
    )

    assert moderator.to == ("a@example.test", "b@example.test")
    assert moderator.reply_to == "ana@example.test"
    assert moderator.subject == "New speaker booking request: Streaming with Kafka"
    assert "https://hub.example.test/Admin" in moderator.body
    assert "2027-02-10 18:00 to 2027-02-10 19:00 (Asia/Manila)" in moderator.body
    assert speaker.to == ("ana@example.test",)
    assert speaker.body.startswith("Hi Ana Cruz,")


def test_new_booking_without_moderators_only_confirms_with_the_speaker():
    emails = new_booking_emails(BOOKING, set())

    assert [email.to for email in emails] == [("ana@example.test",)]


def test_user_text_cannot_add_email_headers():
    booking = dict(BOOKING, talk_title="Hi\r\nBcc: victim@example.test", email="x\n@example.test")

    emails = new_booking_emails(booking, {"mod@example.test"})

    assert [email.subject for email in emails] == [
        "New speaker booking request: Hi Bcc: victim@example.test"
    ]
    assert emails[0].reply_to == ""


@pytest.mark.parametrize("status", ["Approved", "Confirmed", "Tentative", "Cancelled"])
def test_status_change_emails_the_speaker(status):
    email = booking_status_email(BOOKING, status)

    assert email is not None
    assert email.to == ("ana@example.test",)
    assert email.subject == f"Your speaker request is {status}: Streaming with Kafka"


def test_moving_back_to_requested_sends_nothing():
    assert booking_status_email(BOOKING, "Requested") is None


class FakeSMTP:
    sent: list = []

    def __init__(self, host, port, timeout):
        self.calls = [("connect", host, port)]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context):
        self.calls.append(("starttls",))

    def login(self, username, password):
        FakeSMTP.login_as = (username, password)

    def send_message(self, message):
        FakeSMTP.sent.append(message)


def test_smtp_sends_every_email_over_one_connection(monkeypatch):
    FakeSMTP.sent = []
    monkeypatch.setattr(notifications.smtplib, "SMTP", FakeSMTP)
    emails = new_booking_emails(BOOKING, {"mod@example.test"})

    assert send_emails(SMTP, emails) == 2

    assert FakeSMTP.login_as == ("dep@example.test", "app-password")
    first = FakeSMTP.sent[0]
    assert first["From"] == "DEP Events Hub <dep@example.test>"
    assert first["Reply-To"] == "ana@example.test"


def test_mailjet_sends_every_email_in_one_request(monkeypatch):
    calls = []

    class Response:
        def raise_for_status(self):
            pass

    def post(url, auth, json, timeout):
        calls.append((url, auth, json))
        return Response()

    monkeypatch.setattr(notifications.requests, "post", post)

    assert send_emails(MAILJET, new_booking_emails(BOOKING, {"mod@example.test"})) == 2

    url, auth, body = calls[0]
    assert (url, auth) == (notifications.MAILJET_SEND_URL, ("key", "secret"))
    assert body["Messages"][0]["ReplyTo"] == {"Email": "ana@example.test"}
    assert body["Messages"][1]["To"] == [{"Email": "ana@example.test"}]


def test_a_failed_send_is_logged_not_raised(monkeypatch, caplog):
    def refuse(*args, **kwargs):
        raise OSError("connection refused for ana@example.test")

    monkeypatch.setattr(notifications.smtplib, "SMTP", refuse)

    assert send_emails(SMTP, [Email(to=("ana@example.test",), subject="s", body="b")]) == 0
    assert "OSError" in caplog.text
    assert "ana@example.test" not in caplog.text


def test_nothing_is_sent_when_email_is_off(monkeypatch):
    monkeypatch.setattr(notifications.smtplib, "SMTP", None)

    assert send_emails(EmailSettings(), [Email(to=("a@example.test",), subject="s", body="b")]) == 0


# --- Sponsor requests ---

SPONSOR_REQUEST = {
    "event_title": "DataMasters Episode 15",
    "event_datetime": "2027-01-16T11:00:00Z",
    "organisation": "Acme Data",
    "contact_name": "Juan Dela Cruz",
    "email": "juan@example.test",
    "offers": "Venue; Food and drinks",
    "message": "We can host up to 60 people.",
}


def test_a_sponsor_request_alerts_moderators_and_confirms_to_the_sponsor():
    alert, confirmation = notifications.new_sponsor_request_emails(
        SPONSOR_REQUEST, {"mod@example.test"}, "https://hub.example.test/Admin"
    )

    assert alert.to == ("mod@example.test",)
    assert alert.subject == "New sponsor request: Acme Data"
    assert alert.reply_to == "juan@example.test"
    assert "Event: DataMasters Episode 15 (2027-01-16 19:00 Asia/Manila)" in alert.body
    assert "Offering: Venue; Food and drinks" in alert.body
    assert "https://hub.example.test/Admin" in alert.body
    assert confirmation.to == ("juan@example.test",)
    assert confirmation.body.startswith("Hi Juan Dela Cruz,")


def test_a_sponsor_request_for_any_event_says_so():
    request = {**SPONSOR_REQUEST, "event_title": "", "event_datetime": "", "offers": ""}

    alert, _ = notifications.new_sponsor_request_emails(request, {"mod@example.test"})

    assert "Event: Any upcoming event" in alert.body
    assert "Offering: See message" in alert.body


def test_sponsor_text_cannot_add_email_headers():
    request = {**SPONSOR_REQUEST, "organisation": "Acme\r\nBcc: victim@example.test"}

    alert, _ = notifications.new_sponsor_request_emails(request, {"mod@example.test"})

    assert "\n" not in alert.subject and "\r" not in alert.subject


def test_no_moderators_means_only_the_sponsor_is_emailed():
    emails = notifications.new_sponsor_request_emails(SPONSOR_REQUEST, set())

    assert [email.to for email in emails] == [("juan@example.test",)]
