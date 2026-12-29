"""Event feedback storage: one rating per signed-in person per event.

The rule is enforced by a UNIQUE index on ``(event_id, rater_key)`` in SQLite,
so it holds for concurrent submissions and for every write path. Raters are
identified by a hash of their identity provider's stable account ID; the email
address is never stored.
"""

from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
from collections.abc import Mapping
from enum import Enum
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)

FEEDBACK_COLUMNS = ["event_id", "event_title", "rating", "comment", "submitted_at", "rater_key"]
SQLITE_EXTENSIONS = (".db", ".sqlite", ".sqlite3")
MIN_RATING = 1
MAX_RATING = 5
UNIQUE_RATER_INDEX = "feedback_one_rating_per_rater"


class FeedbackStorageError(RuntimeError):
    """The configured feedback store cannot accept a rating."""


class SaveResult(Enum):
    SAVED = "saved"
    ALREADY_RATED = "already_rated"


def rater_key(user_info: Mapping[str, Any]) -> str | None:
    """Return a stable, non-reversible key for a signed-in rater.

    Uses the OpenID Connect issuer and subject, which stay the same when a
    person changes their email address. Returns None when nobody is signed in
    or the provider did not supply both claims.
    """
    if not user_info.get("is_logged_in"):
        return None
    issuer = str(user_info.get("iss") or "").strip()
    subject = str(user_info.get("sub") or "").strip()
    if not issuer or not subject:
        return None
    return hashlib.sha256(f"{issuer}|{subject}".encode()).hexdigest()


def is_sqlite_path(path: str) -> bool:
    return os.path.splitext(str(path).lower())[1] in SQLITE_EXTENSIONS


def ensure_feedback_schema(path: str) -> None:
    """Create the feedback table, or migrate an existing one, in place.

    Rows saved before raters were identified keep a NULL ``rater_key``;
    SQLite treats NULLs as distinct, so they never block a new rating.
    """
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS feedback (
                event_id TEXT,
                event_title TEXT,
                rating REAL,
                comment TEXT,
                submitted_at TEXT,
                rater_key TEXT
            )
            """)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(feedback)").fetchall()}
        if "rater_key" not in columns:
            conn.execute("ALTER TABLE feedback ADD COLUMN rater_key TEXT")
        conn.execute(
            f"CREATE UNIQUE INDEX IF NOT EXISTS {UNIQUE_RATER_INDEX} "
            "ON feedback (event_id, rater_key)"
        )


def load_feedback(path: str) -> pd.DataFrame:
    """Load all feedback rows; a missing or unreadable store yields no rows."""
    empty = pd.DataFrame(columns=FEEDBACK_COLUMNS)
    if not os.path.exists(path):
        return empty
    try:
        if is_sqlite_path(path):
            ensure_feedback_schema(path)
            with sqlite3.connect(path) as conn:
                feedback = pd.read_sql_query("SELECT * FROM feedback", conn)
        else:
            feedback = pd.read_csv(path)
            if "event_id" not in feedback.columns or "rating" not in feedback.columns:
                feedback = pd.read_csv(path, header=None, names=FEEDBACK_COLUMNS[:5])
    except Exception as exc:
        logger.warning("Unable to load feedback data from %s: %s", path, exc)
        return empty
    if "event_id" not in feedback.columns or "rating" not in feedback.columns:
        return empty
    for column in FEEDBACK_COLUMNS:
        if column not in feedback.columns:
            feedback[column] = None
    feedback["event_id"] = feedback["event_id"].astype(str).str.strip()
    return feedback


def rated_event_ids(feedback: pd.DataFrame, rater: str | None) -> set[str]:
    """Event IDs the given rater has already rated."""
    if not rater or feedback is None or feedback.empty or "rater_key" not in feedback.columns:
        return set()
    return set(feedback.loc[feedback["rater_key"] == rater, "event_id"].astype(str))


def save_feedback(path: str, record: Mapping[str, Any]) -> SaveResult:
    """Insert one rating, refusing a second rating of an event by the same rater.

    Raises ValueError for an invalid record and FeedbackStorageError when the
    store cannot enforce one rating per rater (anything but SQLite).
    """
    event_id = str(record.get("event_id") or "").strip()
    rater = str(record.get("rater_key") or "").strip()
    rating = record.get("rating")
    if not event_id:
        raise ValueError("event_id is required")
    if not rater:
        raise ValueError("rater_key is required")
    if isinstance(rating, bool) or not isinstance(rating, int):
        raise ValueError("rating must be a whole number")
    if not MIN_RATING <= rating <= MAX_RATING:
        raise ValueError(f"rating must be between {MIN_RATING} and {MAX_RATING}")
    if not is_sqlite_path(path):
        raise FeedbackStorageError(
            "Feedback can only be saved to a SQLite store (.db), which enforces one "
            f"rating per person per event. Point FEEDBACK_DATA_PATH at a .db file: {path}"
        )

    ensure_feedback_schema(path)
    try:
        with sqlite3.connect(path) as conn:
            conn.execute(
                "INSERT INTO feedback "
                "(event_id, event_title, rating, comment, submitted_at, rater_key) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    event_id,
                    str(record.get("event_title") or ""),
                    rating,
                    str(record.get("comment") or "").strip(),
                    str(record.get("submitted_at") or ""),
                    rater,
                ),
            )
    except sqlite3.IntegrityError:
        return SaveResult.ALREADY_RATED
    return SaveResult.SAVED
