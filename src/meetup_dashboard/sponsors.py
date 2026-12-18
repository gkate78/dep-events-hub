"""Sponsor requests: organisations offering to support a DEP event.

Requests live in their own ``sponsor_requests`` table inside the bookings
database (``EVENT_BOOKINGS_PATH``). That file is already mounted and backed up
in production, so sponsor requests need no extra setup. Only SQLite is
supported: each request is one inserted row, and status changes update that
row alone.

Sponsors sign in with Google. Each request stores a hash of the account
(``requester_key``, the same key as bookings and feedback) to limit how many
requests one account can have waiting for review.
"""

from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

import pandas as pd

TABLE_NAME = "sponsor_requests"
SQLITE_EXTENSIONS = (".db", ".sqlite", ".sqlite3")

SPONSOR_COLUMNS = [
    "id",
    "event_id",
    "event_title",
    "event_datetime",
    "organisation",
    "contact_name",
    "email",
    "offers",
    "message",
    "status",
    "submitted_at",
    "updated_by",
    "updated_at",
    "requester_key",
]

# What a sponsor can offer; stored as a "; "-joined list.
OFFER_OPTIONS = (
    "Venue",
    "Food and drinks",
    "Prizes or giveaways",
    "Swag",
    "Funding",
    "Speakers or mentors",
)

STATUSES = ("New", "Contacted", "Accepted", "Declined")
NEW_STATUS = "New"
# Each Google account may have this many requests waiting for a first response.
MAX_PENDING_SPONSOR_REQUESTS = 3

MAX_LENGTHS = {
    "organisation": 120,
    "contact_name": 120,
    "email": 254,
    "message": 2000,
}
_EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


class SponsorStorageError(RuntimeError):
    """The configured store cannot hold sponsor requests."""


def is_sqlite_path(path: str) -> bool:
    return os.path.splitext(str(path).lower())[1] in SQLITE_EXTENSIONS


def ensure_schema(path: str) -> None:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute(f"""
            CREATE TABLE IF NOT EXISTS {TABLE_NAME} (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL DEFAULT '',
                event_title TEXT NOT NULL DEFAULT '',
                event_datetime TEXT NOT NULL DEFAULT '',
                organisation TEXT NOT NULL,
                contact_name TEXT NOT NULL,
                email TEXT NOT NULL,
                offers TEXT NOT NULL DEFAULT '',
                message TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT '{NEW_STATUS}',
                submitted_at TEXT NOT NULL,
                updated_by TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT '',
                requester_key TEXT NOT NULL DEFAULT ''
            )
            """)


def load_sponsor_requests(path: str) -> pd.DataFrame:
    """All sponsor requests, newest first; none when the store is missing or not SQLite."""
    empty = pd.DataFrame(columns=SPONSOR_COLUMNS)
    if not is_sqlite_path(path) or not os.path.exists(path):
        return empty
    ensure_schema(path)
    with sqlite3.connect(path) as conn:
        frame = pd.read_sql_query(
            f"SELECT {', '.join(SPONSOR_COLUMNS)} FROM {TABLE_NAME} ORDER BY id DESC", conn
        )
    return frame if not frame.empty else empty


def clean_offers(offers: Iterable[str]) -> list[str]:
    """Known offers only, in the order of ``OFFER_OPTIONS``."""
    chosen = {str(offer).strip() for offer in offers}
    return [offer for offer in OFFER_OPTIONS if offer in chosen]


def validate_request(record: Mapping[str, Any]) -> list[str]:
    """Problems with a request, as messages for the sponsor; empty when it can be saved."""
    problems = []
    organisation = str(record.get("organisation") or "").strip()
    contact_name = str(record.get("contact_name") or "").strip()
    email = str(record.get("email") or "").strip()
    offers = clean_offers(record.get("offers") or [])
    message = str(record.get("message") or "").strip()
    if not organisation:
        problems.append("Enter your organisation's name.")
    if not contact_name:
        problems.append("Enter a contact name.")
    if not _EMAIL_PATTERN.fullmatch(email):
        problems.append("A valid email address is needed so organizers can reply.")
    if not offers and not message:
        problems.append("Choose what you can offer, or describe it in the message.")
    for field, limit in MAX_LENGTHS.items():
        if len(str(record.get(field) or "").strip()) > limit:
            problems.append(f"Keep the {field.replace('_', ' ')} under {limit} characters.")
    return problems


def save_sponsor_request(path: str, record: Mapping[str, Any]) -> int:
    """Insert one request and return its id.

    Raises ValueError when the request is invalid and SponsorStorageError when
    the store is not SQLite.
    """
    problems = validate_request(record)
    if problems:
        raise ValueError(" ".join(problems))
    if not is_sqlite_path(path):
        raise SponsorStorageError(
            "Sponsor requests are saved only to a SQLite store (.db). "
            f"Point EVENT_BOOKINGS_PATH at a .db file: {path}"
        )
    ensure_schema(path)
    values = (
        str(record.get("event_id") or "").strip(),
        str(record.get("event_title") or "").strip(),
        str(record.get("event_datetime") or "").strip(),
        str(record.get("organisation") or "").strip(),
        str(record.get("contact_name") or "").strip(),
        str(record.get("email") or "").strip(),
        "; ".join(clean_offers(record.get("offers") or [])),
        str(record.get("message") or "").strip(),
        NEW_STATUS,
        str(record.get("submitted_at") or datetime.now(UTC).isoformat()),
        str(record.get("requester_key") or "").strip(),
    )
    with sqlite3.connect(path) as conn:
        cursor = conn.execute(
            f"INSERT INTO {TABLE_NAME} (event_id, event_title, event_datetime, organisation, "
            "contact_name, email, offers, message, status, submitted_at, requester_key) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            values,
        )
        return int(cursor.lastrowid or 0)


def pending_request_count(requests: pd.DataFrame, requester_key: str) -> int:
    """One account's requests still waiting for a first response."""
    if not requester_key or requests is None or requests.empty:
        return 0
    mine = requests[requests["requester_key"].astype(str) == requester_key]
    return int((mine["status"].astype(str).str.strip() == NEW_STATUS).sum())


def update_status(path: str, request_id: int, status: str, updated_by: str = "") -> bool:
    """Set one request's status; returns whether it changed."""
    if status not in STATUSES:
        raise ValueError(f"Unknown status: {status}")
    if not is_sqlite_path(path) or not os.path.exists(path):
        return False
    ensure_schema(path)
    with sqlite3.connect(path) as conn:
        cursor = conn.execute(
            f"UPDATE {TABLE_NAME} SET status = ?, updated_by = ?, updated_at = ? "
            "WHERE id = ? AND status != ?",
            (status, updated_by, datetime.now(UTC).isoformat(), int(request_id), status),
        )
        return cursor.rowcount > 0
