"""Request emails: alert moderators to new speaker bookings and sponsor offers, and
keep speakers and sponsors informed.

Two senders are supported, chosen by settings:

- Gmail (or any SMTP server) with an app password: ``SMTP_USERNAME`` and
  ``SMTP_PASSWORD``.
- Mailjet: ``MAILJET_API_KEY`` and ``MAILJET_SECRET_KEY``.

``EMAIL_PROVIDER`` (``smtp``, ``mailjet`` or ``none``) picks one explicitly.
Left empty, Mailjet is used when its keys are set, otherwise SMTP when its
login is set, otherwise email is off. Sending never raises: a failed email is
logged and the booking itself is unaffected.
"""

from __future__ import annotations

import logging
import re
import smtplib
import ssl
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formataddr
from typing import Any

import requests

from .bookings import DEP_EVENT_TZ, _display_timestamp

logger = logging.getLogger(__name__)

MAILJET_SEND_URL = "https://api.mailjet.com/v3.1/send"
SEND_TIMEOUT_SECONDS = 15
DEFAULT_SENDER_NAME = "DEP Events Hub"
_EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")

# What each status means for the speaker. "Requested" is the starting status and
# is covered by the confirmation sent on submission.
STATUS_MESSAGES = {
    "approved": "Organizers have approved your request. They will be in touch to confirm details.",
    "confirmed": "Your talk is confirmed. Thank you for speaking at DEP!",
    "tentative": "Organizers have marked your request as tentative while they plan the schedule.",
    "cancelled": "Your request has been cancelled. You are welcome to request another date.",
}


@dataclass(frozen=True)
class EmailSettings:
    provider: str = ""
    sender: str = ""
    sender_name: str = DEFAULT_SENDER_NAME
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = field(default="", repr=False)
    mailjet_api_key: str = ""
    mailjet_secret_key: str = field(default="", repr=False)

    @property
    def enabled(self) -> bool:
        return self.provider in {"smtp", "mailjet"} and bool(self.sender)


@dataclass(frozen=True)
class Email:
    to: tuple[str, ...]
    subject: str
    body: str
    reply_to: str = ""


def load_email_settings(get: Callable[[str], str]) -> EmailSettings:
    """Build settings from ``get(name)``, which returns a setting or ``""``."""
    smtp_username = get("SMTP_USERNAME").strip()
    smtp_password = get("SMTP_PASSWORD").strip()
    mailjet_api_key = get("MAILJET_API_KEY").strip()
    mailjet_secret_key = get("MAILJET_SECRET_KEY").strip()

    provider = get("EMAIL_PROVIDER").strip().casefold()
    if provider not in {"smtp", "mailjet", "none"}:
        if mailjet_api_key and mailjet_secret_key:
            provider = "mailjet"
        elif smtp_username and smtp_password:
            provider = "smtp"
        else:
            provider = "none"
    if provider == "smtp" and not (smtp_username and smtp_password):
        provider = "none"
    if provider == "mailjet" and not (mailjet_api_key and mailjet_secret_key):
        provider = "none"

    try:
        smtp_port = int(get("SMTP_PORT").strip() or 587)
    except ValueError:
        smtp_port = 587

    return EmailSettings(
        provider="" if provider == "none" else provider,
        # Gmail sends only from the signed-in account (or its verified aliases).
        sender=get("EMAIL_FROM").strip() or smtp_username,
        sender_name=get("EMAIL_FROM_NAME").strip() or DEFAULT_SENDER_NAME,
        smtp_host=get("SMTP_HOST").strip() or "smtp.gmail.com",
        smtp_port=smtp_port,
        smtp_username=smtp_username,
        smtp_password=smtp_password,
        mailjet_api_key=mailjet_api_key,
        mailjet_secret_key=mailjet_secret_key,
    )


def _one_line(value: Any, limit: int = 120) -> str:
    """Collapse whitespace so user text can't add email headers or lines."""
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _valid_addresses(addresses: Iterable[str]) -> tuple[str, ...]:
    seen: list[str] = []
    for address in addresses:
        address = str(address or "").strip()
        if _EMAIL_PATTERN.fullmatch(address) and address not in seen:
            seen.append(address)
    return tuple(seen)


def _when(booking: Mapping[str, Any]) -> str:
    duration = int(booking.get("duration_minutes") or 60)
    return f"{_display_timestamp(booking.get('requested_datetime'), duration)} ({DEP_EVENT_TZ})"


def _details(booking: Mapping[str, Any]) -> str:
    return "\n".join(
        [
            f"Speaker: {_one_line(booking.get('speaker_name'))}",
            f"Email: {_one_line(booking.get('email'))}",
            f"Talk: {_one_line(booking.get('talk_title'), 200)}",
            f"When: {_when(booking)}",
            f"Duration: {int(booking.get('duration_minutes') or 60)} minutes",
            f"Format: {_one_line(booking.get('preferred_format'))}",
            f"Summary: {str(booking.get('talk_summary') or '').strip() or 'None'}",
            f"Availability notes: {str(booking.get('availability_notes') or '').strip() or 'None'}",
        ]
    )


def new_booking_emails(
    booking: Mapping[str, Any], moderators: Iterable[str], admin_url: str = ""
) -> list[Email]:
    """An alert for moderators and a confirmation for the speaker."""
    emails: list[Email] = []
    title = _one_line(booking.get("talk_title"), 80)
    speaker_email = (_valid_addresses([str(booking.get("email") or "")]) or ("",))[0]

    moderator_to = _valid_addresses(sorted(moderators))
    if moderator_to:
        review = f"\n\nReview it on the Admin page: {admin_url}" if admin_url else ""
        emails.append(
            Email(
                to=moderator_to,
                subject=f"New speaker booking request: {title}",
                body=(
                    "A new speaker booking request is waiting for review.\n\n"
                    f"{_details(booking)}{review}\n\n"
                    "Reply to this email to contact the speaker."
                ),
                reply_to=speaker_email,
            )
        )

    if speaker_email:
        emails.append(
            Email(
                to=(speaker_email,),
                subject=f"We received your speaker request: {title}",
                body=(
                    f"Hi {_one_line(booking.get('speaker_name')) or 'there'},\n\n"
                    "Thank you for offering to speak at Data Engineering Pilipinas. "
                    "Organizers will review your request and email you when its status "
                    "changes.\n\n"
                    f"{_details(booking)}\n\n"
                    "— DEP Events Hub"
                ),
            )
        )
    return emails


def booking_status_email(booking: Mapping[str, Any], status: str) -> Email | None:
    """Tell the speaker their request's new status, when it means something to them."""
    message = STATUS_MESSAGES.get(str(status).strip().casefold())
    speaker_email = _valid_addresses([str(booking.get("email") or "")])
    if not message or not speaker_email:
        return None
    title = _one_line(booking.get("talk_title"), 80)
    label = str(status).strip().capitalize()
    return Email(
        to=speaker_email,
        subject=f"Your speaker request is {label}: {title}",
        body=(
            f"Hi {_one_line(booking.get('speaker_name')) or 'there'},\n\n"
            f"{message}\n\n"
            f"Talk: {_one_line(booking.get('talk_title'), 200)}\n"
            f"When: {_when(booking)}\n"
            f"Status: {label}\n\n"
            "— DEP Events Hub"
        ),
    )


def _sponsor_event(request: Mapping[str, Any]) -> str:
    title = _one_line(request.get("event_title"), 200)
    if not title:
        return "Any upcoming event"
    when = str(request.get("event_datetime") or "").strip()
    return f"{title} ({_display_timestamp(when)} {DEP_EVENT_TZ})" if when else title


def _sponsor_details(request: Mapping[str, Any]) -> str:
    return "\n".join(
        [
            f"Organisation: {_one_line(request.get('organisation'))}",
            f"Contact: {_one_line(request.get('contact_name'))}",
            f"Email: {_one_line(request.get('email'))}",
            f"Event: {_sponsor_event(request)}",
            f"Offering: {_one_line(request.get('offers'), 300) or 'See message'}",
            f"Message: {str(request.get('message') or '').strip() or 'None'}",
        ]
    )


def new_sponsor_request_emails(
    request: Mapping[str, Any], moderators: Iterable[str], admin_url: str = ""
) -> list[Email]:
    """An alert for moderators and a confirmation for the sponsor."""
    emails: list[Email] = []
    organisation = _one_line(request.get("organisation"), 80)
    sponsor_email = (_valid_addresses([str(request.get("email") or "")]) or ("",))[0]

    moderator_to = _valid_addresses(sorted(moderators))
    if moderator_to:
        review = f"\n\nReview it on the Admin page: {admin_url}" if admin_url else ""
        emails.append(
            Email(
                to=moderator_to,
                subject=f"New sponsor request: {organisation}",
                body=(
                    "An organisation has offered to sponsor a DEP event.\n\n"
                    f"{_sponsor_details(request)}{review}\n\n"
                    "Reply to this email to contact the sponsor."
                ),
                reply_to=sponsor_email,
            )
        )

    if sponsor_email:
        emails.append(
            Email(
                to=(sponsor_email,),
                subject="We received your offer to sponsor a DEP event",
                body=(
                    f"Hi {_one_line(request.get('contact_name')) or 'there'},\n\n"
                    "Thank you for offering to support Data Engineering Pilipinas. "
                    "Organizers will review your offer and reply to this email address.\n\n"
                    f"{_sponsor_details(request)}\n\n"
                    "— DEP Events Hub"
                ),
            )
        )
    return emails


def _smtp_message(settings: EmailSettings, email: Email) -> EmailMessage:
    message = EmailMessage()
    message["From"] = formataddr((settings.sender_name, settings.sender))
    message["To"] = ", ".join(email.to)
    message["Subject"] = email.subject
    if email.reply_to:
        message["Reply-To"] = email.reply_to
    message.set_content(email.body)
    return message


def _send_smtp(settings: EmailSettings, emails: list[Email]) -> int:
    context = ssl.create_default_context()
    smtp: smtplib.SMTP
    if settings.smtp_port == 465:
        smtp = smtplib.SMTP_SSL(
            settings.smtp_host, settings.smtp_port, timeout=SEND_TIMEOUT_SECONDS, context=context
        )
    else:
        smtp = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=SEND_TIMEOUT_SECONDS)
    sent = 0
    with smtp:
        if settings.smtp_port != 465:
            smtp.starttls(context=context)
        smtp.login(settings.smtp_username, settings.smtp_password)
        for email in emails:
            smtp.send_message(_smtp_message(settings, email))
            sent += 1
    return sent


def _send_mailjet(settings: EmailSettings, emails: list[Email]) -> int:
    messages = []
    for email in emails:
        message: dict[str, Any] = {
            "From": {"Email": settings.sender, "Name": settings.sender_name},
            "To": [{"Email": address} for address in email.to],
            "Subject": email.subject,
            "TextPart": email.body,
        }
        if email.reply_to:
            message["ReplyTo"] = {"Email": email.reply_to}
        messages.append(message)
    response = requests.post(
        MAILJET_SEND_URL,
        auth=(settings.mailjet_api_key, settings.mailjet_secret_key),
        json={"Messages": messages},
        timeout=SEND_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return len(messages)


def send_emails(settings: EmailSettings, emails: Iterable[Email | None]) -> int:
    """Send the emails and return how many went out. Never raises."""
    to_send = [email for email in emails if email is not None and email.to]
    if not to_send or not settings.enabled:
        return 0
    try:
        if settings.provider == "mailjet":
            return _send_mailjet(settings, to_send)
        return _send_smtp(settings, to_send)
    except Exception as exc:  # A failed email must never break a booking.
        # Only the error type: messages can echo addresses or server replies.
        logger.warning(
            "Sending %d email(s) via %s failed: %s",
            len(to_send),
            settings.provider,
            type(exc).__name__,
        )
        return 0
