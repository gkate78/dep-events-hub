import base64
import html
import json
import logging
import os
import random
import re
import sqlite3
import threading
import time as time_module
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from datetime import time as dt_time
from typing import Any, cast
from urllib.parse import quote_plus, urlparse

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _resolve_data_path(path: str) -> str:
    value = str(path or "").strip()
    if not value:
        return ""
    value = os.path.expanduser(value)
    return value if os.path.isabs(value) else os.path.abspath(os.path.join(ROOT_DIR, value))


def _load_local_dotenv() -> None:
    dotenv_path = os.path.join(ROOT_DIR, ".env")
    if not os.path.exists(dotenv_path):
        return

    try:
        with open(dotenv_path, encoding="utf-8") as handle:
            for line in handle:
                raw = line.strip()
                if not raw or raw.startswith("#"):
                    continue
                if "=" not in raw:
                    continue
                key, value = raw.split("=", 1)
                key = key.strip()
                value = value.strip()
                if not key:
                    continue
                if (value.startswith('"') and value.endswith('"')) or (
                    value.startswith("'") and value.endswith("'")
                ):
                    value = value[1:-1]
                if key not in os.environ:
                    os.environ[key] = value
    except OSError:
        pass


_load_local_dotenv()

import numpy as np
import pandas as pd
import plotly.express as px
import requests
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from . import data_quality, insights, member_estimates, notifications, sponsors
from .bookings import (
    DEFAULT_EVENT_DURATION_MINUTES,
    DEP_EVENT_TZ,
    _display_timestamp,
    first_booking_conflict,
    first_event_conflict_row,
    format_booking_conflict_message,
    format_event_conflict_message,
    load_event_bookings,
    pending_request_count,
    save_event_booking,
    save_event_bookings,
    update_event_booking_status,
)
from .feedback import (
    FeedbackStorageError,
    SaveResult,
    load_feedback,
    rated_event_ids,
    rater_key,
    save_feedback,
)
from .metrics import (
    build_speaker_leaderboard,
    speaker_appearances,
    speaker_identity_key,
    split_speaker_names,
)
from .moderators import (
    moderator_email,
    parse_moderator_emails,
    password_lockout_remaining,
    passwords_match,
)
from .navigation import HOME, NAV_ENABLED_KEY, NAV_ITEMS, NavGroup
from .series import BY_SLUG, SERIES, series_for_title


def clean_title(title):
    """Title text without emojis or line breaks. Escape it for where it goes."""
    # Remove emojis
    emoji_pattern = re.compile(
        "["
        "\U0001f600-\U0001f64f"  # emoticons
        "\U0001f300-\U0001f5ff"  # symbols & pictographs
        "\U0001f680-\U0001f6ff"  # transport & map symbols
        "\U0001f1e0-\U0001f1ff"  # flags (iOS)
        "\U00002700-\U000027bf"  # Dingbats
        "\U000024c2-\U0001f251"
        "]+",
        flags=re.UNICODE,
    )
    clean = emoji_pattern.sub(r"", str(title))
    return clean.replace("\t", " ").replace("\n", " ").strip()


def sanitize_title(title):
    """``clean_title`` escaped for Markdown (links, tables, list items)."""
    clean = clean_title(title)
    return clean.replace("[", "\\[").replace("]", "\\]").replace("|", "\\|").replace("`", "\\`")


def _query_param_value(name: str) -> str | None:
    if hasattr(st, "query_params"):
        params = st.query_params
    else:
        params = st.experimental_get_query_params()  # type: ignore[attr-defined]
    raw_value = params.get(name)
    if isinstance(raw_value, list):
        raw_value = raw_value[0] if raw_value else None
    if raw_value is None:
        return None
    value = str(raw_value).strip()
    return value or None


def is_mobile_client(headers) -> bool:
    """Whether the request comes from a phone, judged from its headers.

    Chromium browsers send ``Sec-CH-UA-Mobile`` (``?1`` on phones); others are
    judged by "Mobi" in the User-Agent, which phones include and tablets and
    desktops don't. Unknown requests count as desktop. This replaces a width
    probe that reloaded the page on every first visit.
    """
    hint = (headers.get("Sec-CH-UA-Mobile") or "").strip()
    if hint in ("?1", "?0"):
        return hint == "?1"
    return "Mobi" in (headers.get("User-Agent") or "")


def _request_headers():
    return st.context.headers


def safe_rerun() -> None:
    if hasattr(st, "rerun"):
        st.rerun()
    elif hasattr(st, "experimental_rerun"):
        st.experimental_rerun()
    else:
        raise RuntimeError("Streamlit rerun is unavailable")


def _oidc_configured() -> bool:
    try:
        return "auth" in st.secrets
    except StreamlitSecretNotFoundError:
        return False


def moderator_auth_mode() -> str:
    """Return "oidc", "password", or "disabled".

    Identity sign-in replaces the shared password whenever it is configured.
    """
    if MODERATOR_EMAILS and _oidc_configured():
        return "oidc"
    if ADMIN_PASSWORD:
        return "password"
    return "disabled"


def current_moderator() -> str | None:
    """Return who is acting as moderator, or None when nobody is signed in."""
    mode = moderator_auth_mode()
    if mode == "oidc":
        return moderator_email(st.user.to_dict(), MODERATOR_EMAILS)
    if mode == "password" and st.session_state.get("is_moderator", False):
        return "shared password"
    return None


def is_moderator_authenticated() -> bool:
    return current_moderator() is not None


def current_rater_key() -> str | None:
    """Key identifying the signed-in attendee for feedback, or None."""
    if not _oidc_configured():
        return None
    return rater_key(st.user.to_dict())


# Each Google account may have this many booking requests waiting for review.
MAX_PENDING_BOOKINGS = 3


def current_booker() -> dict[str, str] | None:
    """The signed-in Google account requesting a speaker slot, or None.

    Needs a stable account key (for the request limit) and an email address
    (for organizers to reply), so both must come from the sign-in.
    """
    if not _oidc_configured():
        return None
    info = st.user.to_dict()
    key = rater_key(info)
    email = str(info.get("email") or "").strip()
    if not key or not email:
        return None
    return {"key": key, "email": email, "name": str(info.get("name") or "").strip()}


# Streamlit's st.login() always returns people to the home page ("/"), with no
# setting to change it. To send them back to the page where they pressed
# "Sign in", that page leaves a short-lived cookie naming itself, and the home page
# follows it once after sign-in. The cookie holds only the page name, plus the
# chosen date when they were booking a slot ("calendar.2027-01-15"), so the
# booking form opens again. It says nothing about the user.
SIGN_IN_RETURN_COOKIE = "dep_after_sign_in"
SIGN_IN_RETURN_SECONDS = 600
SIGN_IN_RETURN_PAGES = {
    "events": "views/01_Events.py",
    "feedback": "views/03_Feedback.py",
    "calendar": "views/02_Booking_Calendar.py",
    "admin": "views/06_Admin.py",
    "sponsor": "views/05_Sponsor.py",
}
_SIGN_IN_RETURNED_KEY = "dep_sign_in_returned"


def _sign_in_return_cookie_script(value: str, max_age: int) -> str:
    return f"""
<script>
  try {{
    const secure = window.parent.location.protocol === "https:" ? "; Secure" : "";
    window.parent.document.cookie =
      "{SIGN_IN_RETURN_COOKIE}={value}; Path=/; Max-Age={max_age}; SameSite=Lax" + secure;
  }} catch (error) {{
    // Without the cookie, sign-in still works and lands on the home page.
  }}
</script>
"""


def _write_sign_in_return_cookie(value: str, max_age: int) -> None:
    # st.iframe rejects height=0, so the frame is 1px. tab_index=-1 keeps
    # keyboard users from landing on a frame with nothing in it.
    st.iframe(_sign_in_return_cookie_script(value, max_age), height=1, tab_index=-1)


def _sign_in_return_cookie() -> str | None:
    try:
        return st.context.cookies.get(SIGN_IN_RETURN_COOKIE)
    except Exception:
        return None


def _signed_in() -> bool:
    return _oidc_configured() and bool(st.user.to_dict().get("is_logged_in"))


def remember_sign_in_page(booking_day: date | None = None) -> None:
    """Call where a Google sign-in button is shown, so sign-in returns here.

    ``booking_day`` also reopens the booking form on that date. It must be a real
    date, never text from the page address: the value goes into a script.
    """
    page = st.session_state.get("DEP_PAGE")
    if page in SIGN_IN_RETURN_PAGES:
        value = f"{page}.{booking_day:%Y-%m-%d}" if booking_day else page
        _write_sign_in_return_cookie(value, SIGN_IN_RETURN_SECONDS)


def sign_in_return_page() -> tuple[str, dict[str, str]] | None:
    """Where to send a just-signed-in visitor back to, once per session.

    Returns the page and its query parameters. Visitors can edit the cookie, so an
    unknown page is ignored and only a valid date is passed on.
    """
    if st.session_state.get(_SIGN_IN_RETURNED_KEY) or not _signed_in():
        return None
    name, _, booking_day = (_sign_in_return_cookie() or "").partition(".")
    page = SIGN_IN_RETURN_PAGES.get(name)
    if page is None:
        return None
    try:
        return page, {"book": date.fromisoformat(booking_day).isoformat()}
    except ValueError:
        return page, {}


def forget_sign_in_page() -> None:
    """Clear the return cookie once a signed-in visitor is off the home page."""
    if _sign_in_return_cookie() is not None and _signed_in():
        _write_sign_in_return_cookie("", 0)


def _render_oidc_moderator_access():
    if not st.user.is_logged_in:
        remember_sign_in_page()
        if st.button("Sign in with Google", key="admin_oidc_sign_in"):
            st.login()
        return
    if current_moderator():
        st.success(f"Signed in as {st.user.get('email', '')}")
    else:
        # Attendees sign in with the same Google login to rate events.
        st.caption(f"Signed in as {st.user.get('email', '')}. Not a moderator account.")
    if st.button("Sign out", key="admin_oidc_sign_out"):
        st.logout()


def _render_password_moderator_access():
    if st.session_state.get("is_moderator", False):
        st.success("Moderator signed in")
        if st.button("Sign out", key="admin_sign_out"):
            st.session_state.pop("is_moderator", None)
            safe_rerun()
        return
    password = st.text_input(
        "Moderator password",
        type="password",
        key="admin_password_input",
    )
    if not st.button("Sign in", key="admin_sign_in"):
        return
    failures = int(st.session_state.get("admin_password_failures", 0))
    wait = password_lockout_remaining(
        failures, st.session_state.get("admin_password_failed_at"), time_module.time()
    )
    if wait > 0:
        st.error(f"Too many failed attempts. Try again in {int(wait) + 1} seconds.")
        return
    if passwords_match(password, ADMIN_PASSWORD):
        st.session_state.pop("admin_password_failures", None)
        st.session_state.pop("admin_password_failed_at", None)
        st.session_state["is_moderator"] = True
        safe_rerun()
    else:
        st.session_state["admin_password_failures"] = failures + 1
        st.session_state["admin_password_failed_at"] = time_module.time()
        logger.warning("Failed moderator password attempt")
        st.error("Invalid moderator password")


def render_moderator_access():
    with st.container(border=True):
        st.subheader("Moderator access")
        mode = moderator_auth_mode()
        if mode == "oidc":
            _render_oidc_moderator_access()
        elif mode == "password":
            _render_password_moderator_access()
        else:
            st.info("Moderator access is not configured. Admin console is disabled.")


# -------------------
# Config
# -------------------

API_URL = "https://api.meetup.com/gql-ext"
URLNAME = "data-engineering-pilipinas"
SPEAKER_OVERRIDES_PATH = _resolve_data_path(
    os.getenv("SPEAKER_OVERRIDES_PATH", "data/speaker_overrides.db")
)
SPEAKER_ALIASES_SEED_PATH = os.path.join(os.path.dirname(__file__), "speaker_aliases.csv")
SNAPSHOT_PATH = _resolve_data_path(os.getenv("SNAPSHOT_PATH", "cache/meetup_snapshot.db"))
SNAPSHOT_BACKEND = os.getenv("SNAPSHOT_BACKEND", "file").strip().lower()
SNAPSHOT_S3_BUCKET = os.getenv("SNAPSHOT_S3_BUCKET", "").strip()
SNAPSHOT_S3_KEY = os.getenv("SNAPSHOT_S3_KEY", "meetup/meetup_snapshot.json").strip()
REQUEST_TIMEOUT = (
    float(os.getenv("REQUEST_CONNECT_TIMEOUT", "5")),
    float(os.getenv("REQUEST_READ_TIMEOUT", "30")),
)
MAX_RETRIES = int(os.getenv("API_MAX_RETRIES", "4"))
RETRY_BASE_SECONDS = float(os.getenv("API_RETRY_BASE_SECONDS", "1.5"))
_page_value = (
    st.session_state.get("DEP_PAGE")
    if "DEP_PAGE" in st.session_state
    else os.getenv("DEP_PAGE", "all")
)
PAGE_VIEW = str(_page_value or "").strip().lower()

# How old the saved Meetup data may get (seconds) before a visit refreshes it in the
# background. Increase to reduce API calls. Default to 24 hours since the meetup data
# doesn't change frequently.
DATA_TTL_SECONDS = int(os.getenv("DATA_TTL_SECONDS", "86400"))
# Shortest wait between two background refreshes, so a failing API isn't called on every visit.
REFRESH_RETRY_SECONDS = 900
# Shown in the footer when a page uses the saved data.
SAVED_SOURCE = "Meetup, saved copy"

logger = logging.getLogger("dep_meetup")
if not logger.handlers:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )

MEETUP_TOKEN = os.getenv("MEETUP_TOKEN", "").strip()
FEEDBACK_FORM_URL = os.getenv("FEEDBACK_FORM_URL", "").strip()
FEEDBACK_DATA_PATH = _resolve_data_path(os.getenv("FEEDBACK_DATA_PATH", "data/feedback.db"))
EVENT_BOOKINGS_PATH = _resolve_data_path(os.getenv("EVENT_BOOKINGS_PATH", "data/event_bookings.db"))
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "").strip()
if not MEETUP_TOKEN:
    try:
        MEETUP_TOKEN = st.secrets["MEETUP_TOKEN"].strip()
    except (StreamlitSecretNotFoundError, KeyError):
        MEETUP_TOKEN = ""

if not ADMIN_PASSWORD:
    try:
        ADMIN_PASSWORD = st.secrets["ADMIN_PASSWORD"].strip()
    except (StreamlitSecretNotFoundError, KeyError):
        ADMIN_PASSWORD = ""

_moderator_emails_raw = os.getenv("MODERATOR_EMAILS", "").strip()
if not _moderator_emails_raw:
    try:
        _moderator_emails_raw = st.secrets["MODERATOR_EMAILS"]
    except (StreamlitSecretNotFoundError, KeyError):
        _moderator_emails_raw = ""
MODERATOR_EMAILS = parse_moderator_emails(_moderator_emails_raw)


def _setting(name: str) -> str:
    """A setting from the environment, else from Streamlit secrets, else ""."""
    value = os.getenv(name, "").strip()
    if value:
        return value
    try:
        return str(st.secrets.get(name, "") or "").strip()
    except StreamlitSecretNotFoundError:
        return ""


EMAIL_SETTINGS = notifications.load_email_settings(_setting)
# Public address of the site, used for links in emails. When empty, the address
# the moderator or speaker is using is taken from the browser request.
APP_URL = _setting("APP_URL").rstrip("/")


def _site_url() -> str:
    if APP_URL:
        return APP_URL
    try:
        parts = urlparse(str(st.context.url or ""))
    except Exception:
        return ""
    if parts.scheme in {"http", "https"} and parts.netloc:
        return f"{parts.scheme}://{parts.netloc}"
    return ""


def send_booking_emails(emails: Iterable[notifications.Email | None]) -> None:
    """Send in the background so a slow mail server doesn't hold up the page."""
    emails = [email for email in emails if email is not None]
    if not emails or not EMAIL_SETTINGS.enabled:
        return
    threading.Thread(
        target=notifications.send_emails,
        args=(EMAIL_SETTINGS, emails),
        name="booking-emails",
        daemon=True,
    ).start()


# -------------------
# GraphQL Queries
# -------------------
QUERY_MEMBERS = """
query getGroupMembers($urlname: String!) {
  groupByUrlname(urlname: $urlname) {
    stats {
      memberCounts {
        all
      }
    }
  }
}
"""

QUERY_UPCOMING = """
query getUpcomingGroupEvents($urlname: String!, $first: Int!) {
  groupByUrlname(urlname: $urlname) {
    events(first: $first, status: ACTIVE, sort: ASC) {
      totalCount
      edges {
        node {
          id
          title
          eventUrl
          dateTime
          eventType
          rsvps {
            yesCount
          }
          speakerDetails {
            name
            description
          }
        }
      }
    }
  }
}
"""

QUERY_PAST = """
query getPastGroupEvents($urlname: String!, $first: Int!, $after: String) {
  groupByUrlname(urlname: $urlname) {
    events(first: $first, after: $after, status: PAST, sort: DESC) {
      totalCount
      pageInfo {
        hasNextPage
        endCursor
      }
      edges {
        node {
          id
          title
          eventUrl
          dateTime
          eventType
          rsvps {
            yesCount
          }
          speakerDetails {
            name
            description
          }
        }
      }
    }
  }
}
"""


def _is_sqlite_path(path: str) -> bool:
    return os.path.splitext(str(path).lower())[1] in {".db", ".sqlite", ".sqlite3"}


def _ensure_snapshot_sqlite_schema(path: str) -> None:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    import sqlite3

    with sqlite3.connect(path) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS snapshot (
                saved_at TEXT,
                member_count INTEGER,
                payload_json TEXT
            )
            """)
        # One row per day (Manila time), kept across refreshes so Insights can
        # chart membership growth. The snapshot table above only keeps the latest.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS member_counts (
                day TEXT PRIMARY KEY,
                member_count INTEGER NOT NULL,
                recorded_at TEXT NOT NULL
            )
            """)
        conn.commit()


def record_member_count(path: str, member_count: int, recorded_at: str) -> None:
    """Store today's member count; a later refresh the same day replaces it."""
    import sqlite3

    _ensure_snapshot_sqlite_schema(path)
    stamp = pd.Timestamp(recorded_at)
    stamp = stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp
    day = stamp.tz_convert(insights.EVENT_TZ).date().isoformat()
    with sqlite3.connect(path) as conn:
        conn.execute(
            """
            INSERT INTO member_counts (day, member_count, recorded_at) VALUES (?, ?, ?)
            ON CONFLICT(day) DO UPDATE SET
                member_count = excluded.member_count,
                recorded_at = excluded.recorded_at
            """,
            (day, int(member_count), recorded_at),
        )
        conn.commit()


def load_member_history(path: str) -> pd.DataFrame:
    """Recorded member counts, oldest first. Empty unless the snapshot is SQLite."""
    import sqlite3

    empty = pd.DataFrame(columns=["day", "member_count"])
    if not _is_sqlite_path(path) or not os.path.exists(path):
        return empty
    try:
        _ensure_snapshot_sqlite_schema(path)
        with sqlite3.connect(path) as conn:
            history = pd.read_sql_query(
                "SELECT day, member_count FROM member_counts ORDER BY day", conn
            )
    except Exception as exc:
        logger.warning("Unable to load member history from %s: %s", path, exc)
        return empty
    history["day"] = pd.to_datetime(history["day"])
    return history


def _save_snapshot_to_sqlite(path: str, payload: dict[str, Any]) -> None:
    import sqlite3

    _ensure_snapshot_sqlite_schema(path)
    json_text = json.dumps(payload, ensure_ascii=False)
    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM snapshot")
        conn.execute(
            "INSERT INTO snapshot (saved_at, member_count, payload_json) VALUES (?, ?, ?)",
            (payload.get("saved_at"), int(payload.get("member_count", 0)), json_text),
        )
        conn.commit()


def _load_snapshot_from_sqlite(path: str) -> dict[str, Any] | None:
    import sqlite3

    if not os.path.exists(path):
        return None
    try:
        _ensure_snapshot_sqlite_schema(path)
        with sqlite3.connect(path) as conn:
            row = conn.execute("SELECT payload_json FROM snapshot LIMIT 1").fetchone()
        if not row or not row[0]:
            return None
        payload = json.loads(row[0])
        return cast(dict[str, Any], payload)
    except Exception as exc:
        logger.warning("Unable to load snapshot data from SQLite %s: %s", path, exc)
        return None


def format_speakers(speakers):
    if not speakers:
        return ""
    if isinstance(speakers, dict):
        speakers = [speakers]
    names = []
    seen = set()
    for s in speakers:
        raw_name = str(s.get("name", "")).strip()
        # Keep only readable name characters for cleaner table output.
        clean_name = re.sub(r"[^A-Za-z0-9Ññ .,'-]", "", raw_name)
        clean_name = re.sub(r"\s+", " ", clean_name).strip(" -_,.")
        key = clean_name.casefold()
        if clean_name and key not in seen:
            seen.add(key)
            names.append(clean_name)
    return ", ".join(names) if names else ""


def normalize_speaker_text(value):
    names = split_speaker_names(value)
    return ", ".join(names) if names else ""


def normalize_speaker_column(df):
    if df is not None and not df.empty and "Speakers" in df.columns:
        # Retain the provider value for auditability; the cleaned column remains
        # convenient for event display and existing downstream code.
        if "Speakers Raw" not in df.columns:
            df["Speakers Raw"] = df["Speakers"]
        df["Speakers"] = df["Speakers"].apply(normalize_speaker_text)
    return df


def _ensure_speaker_overrides_sqlite_schema(path: str) -> None:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    import sqlite3

    with sqlite3.connect(path) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS speaker_overrides (
                event_id TEXT,
                canonical_speakers TEXT
            )
            """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS speakers (
                speaker_id TEXT PRIMARY KEY,
                canonical_name TEXT NOT NULL,
                created_at TEXT
            )
            """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS speaker_aliases (
                alias_key TEXT PRIMARY KEY,
                speaker_id TEXT NOT NULL,
                raw_name TEXT,
                source TEXT,
                reviewed_at TEXT,
                FOREIGN KEY (speaker_id) REFERENCES speakers(speaker_id)
            )
            """)
        speaker_columns = {row[1] for row in conn.execute("PRAGMA table_info(speakers)").fetchall()}
        if "created_at" not in speaker_columns:
            conn.execute("ALTER TABLE speakers ADD COLUMN created_at TEXT")
        alias_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(speaker_aliases)").fetchall()
        }
        for column in ("raw_name", "source", "reviewed_at"):
            if column not in alias_columns:
                conn.execute(f"ALTER TABLE speaker_aliases ADD COLUMN {column} TEXT")
        conn.commit()


def _load_speaker_overrides_from_sqlite(path: str):
    import sqlite3

    if not os.path.exists(path):
        return {}
    _ensure_speaker_overrides_sqlite_schema(path)
    try:
        with sqlite3.connect(path) as conn:
            raw = pd.read_sql_query("SELECT * FROM speaker_overrides", conn)
    except Exception as e:
        logger.warning("Unable to read speaker overrides from SQLite %s: %s", path, e)
        return {}

    required = {"event_id", "canonical_speakers"}
    if not required.issubset(set(raw.columns)):
        logger.warning("Speaker overrides file missing required columns: %s", sorted(required))
        return {}

    clean = raw.copy()
    clean["event_id"] = clean["event_id"].astype(str).str.strip()
    clean["canonical_speakers"] = clean["canonical_speakers"].apply(normalize_speaker_text)
    clean = clean[(clean["event_id"] != "") & (clean["canonical_speakers"] != "")]
    if clean.empty:
        return {}
    return dict(zip(clean["event_id"], clean["canonical_speakers"], strict=False))


def load_speaker_overrides(path):
    if _is_sqlite_path(path):
        return _load_speaker_overrides_from_sqlite(path)

    if not os.path.exists(path):
        return {}
    try:
        raw = pd.read_csv(path)
    except Exception as e:
        logger.warning("Unable to read speaker overrides from %s: %s", path, e)
        return {}

    required = {"event_id", "canonical_speakers"}
    if not required.issubset(set(raw.columns)):
        logger.warning("Speaker overrides file missing required columns: %s", sorted(required))
        return {}

    clean = raw.copy()
    clean["event_id"] = clean["event_id"].astype(str).str.strip()
    clean["canonical_speakers"] = clean["canonical_speakers"].apply(normalize_speaker_text)
    clean = clean[(clean["event_id"] != "") & (clean["canonical_speakers"] != "")]
    if clean.empty:
        return {}
    return dict(zip(clean["event_id"], clean["canonical_speakers"], strict=False))


def load_speaker_aliases(path):
    """Load human-reviewed aliases keyed by their conservative comparison key.

    Alias resolution is intentionally SQLite-only: it relies on a stable
    speaker ID and canonical record, rather than a loose CSV name mapping.
    """
    if not _is_sqlite_path(path):
        return {}
    try:
        _ensure_speaker_overrides_sqlite_schema(path)
        import sqlite3

        with sqlite3.connect(path) as conn:
            aliases = pd.read_sql_query(
                """
                SELECT a.alias_key, a.speaker_id, s.canonical_name
                FROM speaker_aliases AS a
                JOIN speakers AS s ON s.speaker_id = a.speaker_id
                """,
                conn,
            )
    except Exception as e:
        logger.warning("Unable to read speaker aliases from SQLite %s: %s", path, e)
        return {}

    result = {}
    for row in aliases.itertuples(index=False):
        alias_key = speaker_identity_key(row.alias_key)
        speaker_id = str(row.speaker_id).strip()
        canonical_name = str(row.canonical_name).strip()
        if alias_key and speaker_id and canonical_name:
            result[alias_key] = (speaker_id, canonical_name)
    return result


def load_seed_speaker_aliases(path=SPEAKER_ALIASES_SEED_PATH):
    """Load reviewed aliases committed to the repo.

    These cover deployments without a persistent SQLite DB (for example
    Streamlit Community Cloud). Aliases in the runtime DB take precedence.
    """
    try:
        seed = pd.read_csv(path, dtype=str, keep_default_na=False)
    except (OSError, pd.errors.ParserError) as e:
        logger.warning("Unable to read seed speaker aliases from %s: %s", path, e)
        return {}

    result = {}
    for row in seed.itertuples(index=False):
        alias_key = speaker_identity_key(row.alias)
        speaker_id = str(row.speaker_id).strip()
        canonical_name = str(row.canonical_name).strip()
        if alias_key and speaker_id and canonical_name:
            result[alias_key] = (speaker_id, canonical_name)
    return result


def apply_missing_speaker_overrides(df, overrides):
    if df is None or df.empty or not overrides:
        return df, 0
    if "Event ID" not in df.columns or "Speakers" not in df.columns:
        return df, 0

    out = df.copy()
    out["Event ID"] = out["Event ID"].astype(str).str.strip()
    missing_mask = (
        out["Speakers"]
        .fillna("")
        .astype(str)
        .str.strip()
        .str.casefold()
        .isin({"", "-", "nan", "none", "null", "na", "n/a"})
    )
    mapped = out["Event ID"].map(overrides)
    fill_mask = missing_mask & mapped.notna()
    out.loc[fill_mask, "Speakers"] = mapped[fill_mask]
    if "Speakers Raw" in out.columns:
        # The override becomes the auditable identity input when Meetup did
        # not supply a speaker value.
        out.loc[fill_mask, "Speakers Raw"] = mapped[fill_mask]
    return out, int(fill_mask.sum())


# Data columns keep their stored names (snapshots use them); tables show these.
# Meetup's "No. of Attendees" is the RSVP "yes" count, not who checked in.
DISPLAY_COLUMN_NAMES = {"No. of Attendees": "RSVPs"}


def render_responsive_table(df, allow_html_columns=None):
    allow_html_columns = set(allow_html_columns or [])
    safe_df = df.drop(columns=["Speakers Raw"], errors="ignore").copy()
    for col in safe_df.columns:
        if col in allow_html_columns:
            continue
        safe_df[col] = safe_df[col].apply(lambda v: "" if pd.isna(v) else html.escape(str(v)))
    safe_df = safe_df.rename(columns=DISPLAY_COLUMN_NAMES)
    table_html = safe_df.to_html(index=False, escape=False, classes="dep-table")
    st.markdown(f'<div class="table-wrap">{table_html}</div>', unsafe_allow_html=True)


def coerce_bool(value) -> bool | None:
    """Return a Python bool for boolean-like values, or None when unknown.

    DataFrame cells hold NumPy booleans (which fail an ``is True`` check), and
    snapshot round trips can turn booleans into "True"/"False" strings.
    """
    if isinstance(value, str):
        return {"true": True, "false": False}.get(value.strip().lower())
    if isinstance(value, bool | np.bool_):
        return bool(value)
    return None


def format_yes_no(value):
    flag = coerce_bool(value)
    if flag is None:
        return value
    return "Yes" if flag else "No"


def format_event_mode(online_value) -> str:
    """Label an event's "Online?" value for display."""
    flag = coerce_bool(online_value)
    if flag is None:
        return "TBA"
    return "Online" if flag else "In-person"


def _speaker_matches_selection(value, selected_speaker, speaker_aliases):
    selected_key = speaker_identity_key(selected_speaker)
    aliases = speaker_aliases or {}

    for name in split_speaker_names(value):
        name_key = speaker_identity_key(name)
        match = aliases.get(name_key)
        resolved_key = speaker_identity_key(match[1]) if match else name_key
        if resolved_key == selected_key:
            return True
    return False


def speaker_events(df, selected_speaker, speaker_aliases=None):
    if df is None or df.empty or not selected_speaker:
        return pd.DataFrame()
    if "Speakers" not in df.columns:
        return pd.DataFrame()

    events = df.copy()
    source_column = "Speakers Raw" if "Speakers Raw" in events.columns else "Speakers"
    matches = events[source_column].apply(
        lambda value: _speaker_matches_selection(value, selected_speaker, speaker_aliases)
    )
    return events[matches].copy()


def render_monthly_calendar(
    df_events, selected_year, selected_month, feedback_df=None, view_mode="grid"
):
    import calendar

    if df_events.empty:
        st.info("No events to display in the community calendar yet.")
        return

    df = df_events.copy()
    df["Date"] = pd.to_datetime(df["Date and Time"], errors="coerce").dt.date
    month_start = pd.Timestamp(selected_year, selected_month, 1).date()
    month_end = pd.Timestamp(
        selected_year, selected_month, calendar.monthrange(selected_year, selected_month)[1]
    ).date()
    month_df = df[df["Date"].between(month_start, month_end)]
    month_df = month_df.sort_values(["Date", "Date and Time"])

    # Precompute feedback by event
    feedback_by_event = {}
    if (
        feedback_df is not None
        and not feedback_df.empty
        and "event_id" in feedback_df.columns
        and "rating" in feedback_df.columns
    ):
        fb = feedback_df.copy()
        fb["rating"] = pd.to_numeric(fb["rating"], errors="coerce")
        fb = fb.dropna(subset=["rating"])
        feedback_by_event = fb.groupby("event_id", observed=True)["rating"].mean().to_dict()

    # On an empty month, groupby().apply() returns an empty frame whose
    # to_dict() is keyed by column names, not dates, so skip it.
    events_by_day = (
        month_df.groupby("Date", observed=True)
        .apply(lambda d: d.to_dict(orient="records"))
        .to_dict()
        if not month_df.empty
        else {}
    )

    if view_mode == "list":
        if not events_by_day:
            st.info("No events this month.")
        for day, events in sorted(events_by_day.items()):
            st.markdown(f"**{day.strftime('%b %d, %Y')}**")
            for event in events:
                title = sanitize_title(event.get("Event Title", "Untitled"))
                url = event.get("Event URL", "#")
                typ = event.get("Type", "Past")
                online = event.get("Online?", False)
                dt = pd.to_datetime(event.get("Date and Time"), errors="coerce")
                time_label = dt.strftime("%I:%M %p") if not pd.isna(dt) else "TBD"
                speaker = sanitize_title(event.get("Speakers", ""))
                mode = "🌐 Online" if online else "🏢 In-person"
                event_id = str(event.get("Event ID", "")).strip()
                feedback_url = ""
                if FEEDBACK_FORM_URL:
                    feedback_url = (
                        f"{FEEDBACK_FORM_URL}?event_id={quote_plus(event_id)}"
                        f"&title={quote_plus(title)}"
                    )
                feedback_badge = ""
                if event_id in feedback_by_event:
                    feedback_badge = f" ⭐ {feedback_by_event[event_id]:.1f}"
                st.markdown(
                    f"- [{title}]({html.escape(url)}) [{typ}] — {time_label} — {mode} {f'• {speaker}' if speaker else ''}{feedback_badge} "
                    f"[💬 Feedback]({html.escape(feedback_url)})"
                )
        return

    st.info("Use Month Grid view on the calendar page for interactive booking.")


def event_now() -> pd.Timestamp:
    """The current time where events happen. The server's own clock runs on UTC,
    which is still on yesterday's date until 08:00 in Manila."""
    return pd.Timestamp.now(tz=DEP_EVENT_TZ)


def event_today() -> date:
    today: date = event_now().date()
    return today


def _localize_to_event_tz(dt):
    if pd.isna(dt):
        return dt
    if dt.tzinfo is None:
        return dt.tz_localize(DEP_EVENT_TZ)
    return dt.tz_convert(DEP_EVENT_TZ)


def _event_day_tooltip(events, feedback_by_event):
    lines = []
    for event in events:
        title = sanitize_title(event.get("Event Title", "Untitled"))
        dt = pd.to_datetime(event.get("Date and Time"), errors="coerce")
        if not pd.isna(dt):
            dt = _localize_to_event_tz(dt)
        time_label = dt.strftime("%B %d, %Y %I:%M %p") if not pd.isna(dt) else "TBD"
        lines.append(f"{time_label} — {title}")
    return html.escape(" • ".join(lines))


def _calendar_day_state(day, selected_month, events_by_day, today):
    if day.month != selected_month:
        return "other-month"
    has_events = day in events_by_day
    if day < today:
        return "past-event" if has_events else "past"
    if has_events:
        return "event"
    return "open"


def _past_day_tooltip(day):
    return html.escape(f"{day.strftime('%B %d, %Y')} — past date (not bookable)")


def _booking_requests_tooltip(bookings):
    if not bookings:
        return ""
    lines = []
    for booking in bookings:
        start_ts = pd.to_datetime(booking.get("requested_datetime"), errors="coerce")
        if pd.isna(start_ts):
            continue
        start_ts = _localize_to_event_tz(start_ts)
        duration_minutes = int(booking.get("duration_minutes") or DEFAULT_EVENT_DURATION_MINUTES)
        end_ts = start_ts + pd.Timedelta(minutes=duration_minutes)
        speaker = sanitize_title(booking.get("speaker_name", "")).strip()
        status = str(booking.get("status", "Requested")).strip()
        speaker_part = f" by {speaker}" if speaker else ""
        lines.append(
            f"{start_ts.strftime('%I:%M %p')}–{end_ts.strftime('%I:%M %p')}{speaker_part} [{status}]"
        )
    return html.escape(" • ".join(lines))


def _render_booking_sign_in(form_key: str, booking_day: date | None = None) -> None:
    """Shown instead of the booking form to visitors who are not signed in."""
    if not _oidc_configured():
        st.info(
            "Requesting a speaker slot needs Google sign-in, which is not set up on this "
            "site yet. Please contact an organizer to request a slot."
        )
        return
    if st.user.to_dict().get("is_logged_in"):
        st.warning(
            "Your Google sign-in did not share an email address, so a booking request "
            "can't be saved. Please contact an organizer instead."
        )
        _render_google_sign_out(f"{form_key}_sign_out")
        return
    st.caption(
        "Sign in with Google to request a speaker slot. Organizers will reply to your "
        "Google email address."
    )
    remember_sign_in_page(booking_day)
    if st.button("Sign in with Google to book", key=f"{form_key}_sign_in"):
        st.login()


def render_booking_request_form(events_df, default_date=None, form_key="booking_request_form"):
    # Moderators may book for a speaker (any email, no limit); everyone else signs
    # in with Google, books under their own email and has a pending-request limit.
    on_behalf = is_moderator_authenticated()
    booker = current_booker()
    if not on_behalf and booker is None:
        _render_booking_sign_in(form_key, default_date)
        return

    bookings = load_event_bookings(EVENT_BOOKINGS_PATH)
    if not on_behalf and booker is not None:
        _render_google_sign_out(f"{form_key}_sign_out")
        pending = pending_request_count(bookings, booker["key"])
        if pending >= MAX_PENDING_BOOKINGS:
            st.info(
                f"You have {pending} booking requests waiting for review, the most allowed "
                "at once. You can request another slot after organizers respond."
            )
            return
    today = event_today()
    default_day = default_date or today
    if isinstance(default_day, str):
        default_day = pd.to_datetime(default_date).date()

    reset_flag = f"{form_key}_reset"
    saved_flag = "booking_request_saved"
    success_message = st.session_state.pop(saved_flag, False)

    if st.session_state.get(reset_flag):
        for field in [
            f"{form_key}_date",
            f"{form_key}_time",
            f"{form_key}_duration",
            f"{form_key}_speaker",
            f"{form_key}_email",
            f"{form_key}_title",
            f"{form_key}_summary",
            f"{form_key}_format",
            f"{form_key}_notes",
        ]:
            st.session_state.pop(field, None)
        st.session_state.pop(reset_flag, None)

    if booker is not None and not on_behalf:
        st.session_state.setdefault(f"{form_key}_speaker", booker["name"])

    with st.form(form_key):
        if success_message:
            st.success("Booking request saved.")

        booking_date = st.date_input(
            "Booking date",
            value=st.session_state.get(f"{form_key}_date", default_day),
            # A form left open past midnight still holds yesterday's date, and a value
            # below the minimum is an error. Submitting checks the time again.
            min_value=min(today, default_day),
            key=f"{form_key}_date",
        )
        st.markdown(f"**Request a slot on {booking_date.strftime('%B %d, %Y')}**")
        request_time = st.time_input(
            "Start time",
            value=st.session_state.get(f"{form_key}_time", dt_time(18, 0)),
            key=f"{form_key}_time",
        )
        duration_minutes = st.number_input(
            "Duration (minutes)",
            min_value=15,
            max_value=240,
            value=st.session_state.get(f"{form_key}_duration", 60),
            step=15,
            key=f"{form_key}_duration",
        )
        speaker_name = st.text_input("Speaker name", key=f"{form_key}_speaker")
        if on_behalf:
            email = st.text_input(
                "Speaker email (private — used for organizer contact only)",
                key=f"{form_key}_email",
            )
        else:
            email = booker["email"] if booker else ""
            st.text_input(
                "Email (from your Google account; private, used for organizer contact only)",
                value=email,
                disabled=True,
                key=f"{form_key}_google_email",
            )
        talk_title = st.text_input("Talk title", key=f"{form_key}_title")
        talk_summary = st.text_area("Talk summary (optional)", key=f"{form_key}_summary")
        preferred_format = st.selectbox(
            "Preferred format",
            ["Online", "In-person", "Hybrid"],
            key=f"{form_key}_format",
            index=["Online", "In-person", "Hybrid"].index(
                st.session_state.get(f"{form_key}_format", "Online")
            ),
        )
        availability_notes = st.text_area(
            "Availability notes (optional)",
            key=f"{form_key}_notes",
        )
        submit_booking = st.form_submit_button("Submit booking request")

    if submit_booking:
        if not speaker_name.strip() or not email.strip() or not talk_title.strip():
            st.warning("Speaker name, email, and talk title are required.")
        elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email.strip()):
            st.warning("Please enter a valid email address.")
        else:
            requested_dt = pd.Timestamp.combine(booking_date, request_time)
            conflict = first_booking_conflict(bookings, requested_dt, int(duration_minutes))
            if _localize_to_event_tz(requested_dt) <= event_now():
                st.warning("That date and time have passed. Please choose a later one.")
            elif conflict is not None:
                st.error(format_booking_conflict_message(conflict))
            else:
                event_end = requested_dt + pd.Timedelta(minutes=int(duration_minutes))
                event_row = first_event_conflict_row(
                    events_df,
                    requested_dt,
                    event_end,
                    existing_duration_minutes=DEFAULT_EVENT_DURATION_MINUTES,
                )
                if event_row is not None:
                    st.error(format_event_conflict_message(event_row))
                else:
                    record = {
                        "requested_datetime": requested_dt.isoformat(),
                        "duration_minutes": int(duration_minutes),
                        "speaker_name": speaker_name.strip(),
                        "email": email.strip(),
                        "talk_title": talk_title.strip(),
                        "talk_summary": str(talk_summary).strip(),
                        "preferred_format": preferred_format,
                        "availability_notes": str(availability_notes).strip(),
                        "status": "Requested",
                        "submitted_at": datetime.now(UTC).isoformat(),
                        "requester_key": "" if on_behalf or not booker else booker["key"],
                    }
                    save_event_booking(EVENT_BOOKINGS_PATH, record)
                    site = _site_url()
                    send_booking_emails(
                        notifications.new_booking_emails(
                            record, MODERATOR_EMAILS, f"{site}/Admin" if site else ""
                        )
                    )
                    _clear_booking_modal()
                    st.session_state["booking_request_saved"] = True
                    st.session_state[reset_flag] = True
                    st.rerun()


def _clear_booking_modal():
    """Close the booking dialog: forget the chosen date and drop ``?book=``.

    Only the ``book`` parameter is removed, so other query parameters
    survive. Without this the date in the URL reopens the dialog.
    """
    st.session_state.pop("cal_modal_date", None)
    st.query_params.pop("book", None)


@st.dialog("Request a booking slot", on_dismiss=_clear_booking_modal)
def _render_booking_modal(events_df, default_date):
    render_booking_request_form(
        events_df,
        default_date=default_date,
        form_key=f"booking_popup_form_{default_date.isoformat()}",
    )
    if st.button("Cancel", key=f"booking_modal_cancel_{default_date.isoformat()}"):
        _clear_booking_modal()
        st.rerun()


def _calendar_book_query_param():
    params = st.query_params if hasattr(st, "query_params") else st.experimental_get_query_params()
    raw = params.get("book")
    if isinstance(raw, list):
        raw = raw[0] if raw else None
    return str(raw).strip() if raw else None


def _calendar_day_meta(events, feedback_by_event, state):
    if not events:
        return ""

    rating_values = []
    for event in events:
        event_id = str(event.get("Event ID", "")).strip()
        if event_id and event_id in feedback_by_event:
            rating_values.append(feedback_by_event[event_id])

    if rating_values:
        average_rating = sum(rating_values) / len(rating_values)
        return f'<span class="calendar-day-meta">⭐{average_rating:.1f}</span>'

    if len(events) > 1:
        return f'<span class="calendar-day-meta">{len(events)} events</span>'

    return '<span class="calendar-day-meta">•</span>'


def _render_calendar_day_cell(
    day, state, events_by_day, modal_date_raw, feedback_by_event, bookings_by_day
):
    day_number = f'<span class="calendar-day-number">{day.day}</span>'
    booking_tooltip = _booking_requests_tooltip(bookings_by_day.get(day, []))
    if state == "open":
        selected = " selected-open" if modal_date_raw == day.isoformat() else ""
        href = f"?book={day.isoformat()}"
        tooltip = f"{day.strftime('%B %d, %Y')} — available for booking."
        if booking_tooltip:
            tooltip = f"{tooltip} Existing requests: {booking_tooltip}"
        return (
            f'<a class="calendar-day-btn open-slot{selected}" href="{href}" title="{html.escape(tooltip)}">'
            f"{day_number}</a>"
        )
    if state in ("event", "past-event"):
        events = events_by_day.get(day, [])
        tooltip = _event_day_tooltip(events, feedback_by_event)
        if booking_tooltip:
            tooltip = f"{tooltip} • {booking_tooltip}" if tooltip else booking_tooltip
        btn_class = "has-event" if state == "event" else "past-event"
        meta = _calendar_day_meta(events, feedback_by_event, state)
        return (
            f'<div class="calendar-day-btn {btn_class}" title="{tooltip}">{day_number}{meta}</div>'
        )
    if state == "past":
        tooltip = _past_day_tooltip(day)
        if booking_tooltip:
            tooltip = f"{tooltip} • {booking_tooltip}"
        return f'<div class="calendar-day-btn past-empty" title="{tooltip}">' f"{day_number}</div>"
    return f'<div class="calendar-day-btn disabled">{day_number}</div>'


def render_calendar_booking_grid(
    df_events,
    events_df,
    selected_year,
    selected_month,
    feedback_df=None,
    narrow_viewport=False,
):
    import calendar

    book_param = _calendar_book_query_param()
    if book_param:
        st.session_state["cal_modal_date"] = book_param

    df = df_events.copy()
    df["Date"] = pd.to_datetime(df["Date and Time"], errors="coerce").dt.date
    events_by_day = (
        df.groupby("Date", observed=True).apply(lambda d: d.to_dict(orient="records")).to_dict()
    )
    bookings_df = load_event_bookings(EVENT_BOOKINGS_PATH)
    bookings_df = bookings_df[
        ~bookings_df["status"].astype(str).str.strip().str.casefold().eq("cancelled")
    ].copy()
    if not bookings_df.empty:
        bookings_df["Date"] = pd.to_datetime(
            bookings_df["requested_datetime"], errors="coerce"
        ).dt.date
        bookings_by_day = (
            bookings_df.groupby("Date", observed=True)
            .apply(lambda d: d.to_dict(orient="records"))
            .to_dict()
        )
    else:
        bookings_by_day = {}
    feedback_by_event = {}
    if feedback_df is not None and not feedback_df.empty:
        fb = feedback_df.copy()
        fb["rating"] = pd.to_numeric(fb["rating"], errors="coerce")
        fb = fb.dropna(subset=["rating"])
        feedback_by_event = (
            fb.groupby("event_id", observed=True)["rating"].mean().round(1).to_dict()
        )
    today = event_today()
    cal = calendar.Calendar(firstweekday=6)
    month_days = list(cal.monthdatescalendar(selected_year, selected_month))
    modal_date_raw = st.session_state.get("cal_modal_date")

    table_rows = [
        '<table class="calendar-table">',
        "<thead><tr>"
        "<th>Sun</th><th>Mon</th><th>Tue</th><th>Wed</th>"
        "<th>Thu</th><th>Fri</th><th>Sat</th>"
        "</tr></thead>",
        "<tbody>",
    ]
    for week in month_days:
        row_cells = ["<tr>"]
        for day in week:
            state = _calendar_day_state(day, selected_month, events_by_day, today)
            row_cells.append(
                '<td class="calendar-day '
                + ("current-month" if day.month == selected_month else "other-month")
                + '">'
                + _render_calendar_day_cell(
                    day, state, events_by_day, modal_date_raw, feedback_by_event, bookings_by_day
                )
                + "</td>"
            )
        row_cells.append("</tr>")
        table_rows.append("".join(row_cells))
    table_rows.append("</tbody></table>")
    calendar_html = "".join(table_rows)

    st.markdown(
        """
        <style>
        /* Scroll the booking form inside the dialog. By default the backdrop
           scrolls, and a click on its scrollbar counts as a click outside the
           dialog, which closes it and loses the form. The form is the dialog's
           last div; check this in a browser after a Streamlit upgrade, because
           the order of the dialog's parts has changed before. */
        [data-testid="stDialog"] [role="dialog"] {
            display: flex;
            flex-direction: column;
            max-height: calc(100vh - 5rem);
            max-height: calc(100dvh - 5rem);
        }
        [data-testid="stDialog"] [role="dialog"] > h2 {
            flex-shrink: 0;
        }
        [data-testid="stDialog"] [role="dialog"] > div:last-of-type {
            flex: 1 1 auto;
            min-height: 0;
            overflow-y: auto;
            overscroll-behavior: contain;
        }
        .dep-calendar-layout .calendar-table {
            width: 100%;
            border-collapse: collapse;
            table-layout: fixed;
            margin-bottom: 0;
        }
        .dep-calendar-layout .calendar-table-wrapper {
            overflow-x: auto;
            max-width: 560px;
            margin-bottom: 16px;
        }
        .dep-calendar-layout .calendar-table th,
        .dep-calendar-layout .calendar-table td {
            border: 1px solid var(--dep-border);
            padding: 2px;
            vertical-align: top;
        }
        .dep-calendar-layout .calendar-table th {
            background: var(--dep-accent);
            color: #fff;
            font-weight: 700;
            padding: 4px 2px;
            font-size: 0.72rem;
            text-align: center;
        }
        .dep-calendar-layout .calendar-day {
            padding: 2px;
        }
        .dep-calendar-layout .calendar-day.current-month {
            background: var(--dep-surface-muted);
        }
        .dep-calendar-layout .calendar-day.other-month {
            background: var(--dep-surface-soft);
            opacity: 0.55;
        }
        .dep-calendar-layout .calendar-day-btn {
            width: 100%; min-height: 40px; border: 1px solid var(--dep-border); border-radius: 8px;
            font-weight: 700; font-size: 0.8rem; color: var(--dep-text); display: flex;
            flex-direction: column; align-items: center; justify-content: center;
            box-sizing: border-box; text-decoration: none; cursor: default;
            padding: 2px;
            text-align: center;
            white-space: normal;
        }
        .dep-calendar-layout .calendar-day-btn.has-event {
            background: var(--dep-accent-soft); color: var(--dep-accent); box-shadow: inset 0 0 0 2px var(--dep-accent);
        }
        .dep-calendar-layout .calendar-day-btn.past-event {
            background: var(--dep-surface-soft); color: var(--dep-text-soft); box-shadow: inset 0 0 0 2px var(--dep-text-subtle);
        }
        .dep-calendar-layout .calendar-day-btn.past-empty {
            background: var(--dep-surface-soft); color: var(--dep-text-subtle);
        }
        .dep-calendar-layout .calendar-day-btn.disabled {
            background: var(--dep-surface-soft); color: var(--dep-text-subtle); opacity: 0.55;
        }
        .dep-calendar-layout .calendar-day-btn.open-slot {
            background: transparent;
            color: var(--dep-success) !important;
            border-color: var(--dep-success);
            box-shadow: inset 0 0 0 1px var(--dep-success-soft);
            cursor: pointer;
            text-decoration: none;
        }
        .dep-calendar-layout .calendar-day-btn.open-slot:visited {
            color: var(--dep-success) !important;
        }
        .dep-calendar-layout .calendar-day-btn.open-slot:hover {
            background: var(--dep-success-soft);
        }
        .dep-calendar-layout .calendar-day-btn.selected-open {
            background: var(--dep-success);
            color: #fff;
            box-shadow: inset 0 0 0 2px var(--dep-success-border);
        }
        .dep-calendar-layout .booking-modal-summary {
            margin-bottom: 12px;
            color: var(--dep-text-soft);
        }
        .dep-calendar-layout .calendar-day-btn.open-slot .calendar-day-number {
            text-decoration: underline;
        }
        .dep-calendar-layout .calendar-day-number {
            display: block;
            font-size: 0.85rem;
            line-height: 1.2;
        }
        .dep-calendar-layout .calendar-day-meta {
            display: block;
            margin-top: 1px;
            font-size: 0.62rem;
            line-height: 1.2;
            font-weight: 600;
            opacity: 0.85;
        }
        .dep-calendar-layout .calendar-day-btn.has-event .calendar-day-meta {
            color: var(--dep-accent);
        }
        .dep-calendar-layout .calendar-day-btn.past-event .calendar-day-meta {
            color: var(--dep-text-soft);
        }
        .dep-calendar-layout .calendar-day-btn.open-slot .calendar-day-meta {
            background: var(--dep-success);
            color: #fff;
            border-radius: 999px;
            padding: 0 5px;
            line-height: 1.3;
            margin-top: 2px;
        }
        .dep-calendar-layout .calendar-day.compact.other-month .calendar-day-btn {
            opacity: 0.55;
            background: var(--dep-surface-soft);
        }
        .dep-calendar-layout .calendar-legend {
            font-size: 0.85rem; color: var(--dep-text-soft); margin-bottom: 10px;
        }
        .dep-calendar-layout .calendar-legend span {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            margin-right: 16px;
        }
        .dep-calendar-layout .calendar-legend .legend-dot {
            width: 10px;
            height: 10px;
            border-radius: 50%;
            display: inline-block;
        }
        .dep-calendar-layout .calendar-legend .legend-open { background: var(--dep-success); }
        .dep-calendar-layout .calendar-legend .legend-event { background: var(--dep-accent); }
        .dep-calendar-layout .calendar-legend .legend-past { background: var(--dep-text-subtle); }
        .dep-calendar-layout [data-testid="stForm"],
        .dep-calendar-layout [data-testid="stForm"] > div {
            background: transparent !important; border: none !important;
            box-shadow: none !important; padding: 0 !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    # Streamlit renders each markdown call in its own container, so the
    # wrapper, legend, and table must be emitted together for the scoped CSS
    # selectors above to apply.
    calendar_layout_html = (
        '<div class="dep-calendar-layout">'
        '<div class="calendar-legend">'
        '<span><span class="legend-dot legend-open"></span>Open for booking</span>'
        '<span><span class="legend-dot legend-event"></span>Event day</span>'
        '<span><span class="legend-dot legend-past"></span>Past event</span>'
        "</div>"
        '<div class="calendar-table-wrapper">' + calendar_html + "</div></div>"
    )
    st.markdown(calendar_layout_html, unsafe_allow_html=True)


MONTH_FILTER_OPTIONS = ["All"] + [pd.Timestamp(2000, m, 1).strftime("%B") for m in range(1, 13)]


def compact_columns(df, columns):
    """Keep the listed columns that exist, in order, for the compact tables.

    Snapshots can lack a column such as "No. of Attendees", and compact view
    must not fail because of it.
    """
    return df[[column for column in columns if column in df.columns]]


def with_series(df):
    """Return a copy of ``df`` with a "Series" column derived from the title."""
    out = df.copy()
    titles = out["Event Title"] if "Event Title" in out.columns else pd.Series("", index=out.index)
    out["Series"] = [series_for_title(title).name for title in titles]
    return out


def filter_events_by_series(df, series_name):
    """Keep events in the named series; ``ALL_SERIES`` keeps everything."""
    if df is None or df.empty or series_name == ALL_SERIES:
        return df
    return df[with_series(df)["Series"] == series_name]


def series_overview(df_up, df_past) -> list[dict[str, Any]]:
    """Per-series counts with the next and latest event, in ``SERIES`` order.

    Series with no events at all are left out.
    """
    frames = []
    for df, upcoming in ((df_up, True), (df_past, False)):
        if df is not None and not df.empty:
            part = with_series(df)
            part["_when"] = pd.to_datetime(part["Date and Time"], errors="coerce", utc=True)
            part["_upcoming"] = upcoming
            frames.append(part)
    if not frames:
        return []
    events = pd.concat(frames, ignore_index=True)
    overview = []
    for series in SERIES:
        rows = events[events["Series"] == series.name]
        if rows.empty:
            continue
        upcoming_rows = rows[rows["_upcoming"]].dropna(subset=["_when"]).sort_values("_when")
        past_rows = rows[~rows["_upcoming"]].dropna(subset=["_when"]).sort_values("_when")
        overview.append(
            {
                "series": series,
                "total": len(rows),
                "upcoming": len(upcoming_rows),
                "next": upcoming_rows.iloc[0] if not upcoming_rows.empty else None,
                "latest": past_rows.iloc[-1] if not past_rows.empty else None,
            }
        )
    return overview


def event_years(df) -> list[int]:
    """Return the distinct years with a parseable event date, oldest first."""
    if df is None or df.empty or "Date and Time" not in df.columns:
        return []
    years = pd.to_datetime(df["Date and Time"], errors="coerce").dt.year.dropna()
    return sorted(int(year) for year in years.unique())


ALL_YEARS = "All years"
ALL_SERIES = "All series"


def filter_events_by_period(df, year, month_name="All"):
    """Keep events in ``year`` and, unless ``month_name`` is "All", that month.

    ``year`` may be ``ALL_YEARS`` to keep every year. Rows without a parseable
    date are dropped. A missing year yields no rows.
    """
    if df is None or df.empty or year is None:
        return df.iloc[0:0] if df is not None else pd.DataFrame()
    out = df.copy()
    out["Date and Time"] = pd.to_datetime(out["Date and Time"], errors="coerce")
    out = out.dropna(subset=["Date and Time"])
    if year != ALL_YEARS:
        out = out[out["Date and Time"].dt.year == int(year)]
    if month_name != "All":
        month_number = MONTH_FILTER_OPTIONS.index(month_name)
        out = out[out["Date and Time"].dt.month == month_number]
    return out


def format_event_link(title, url):
    # HTML, not Markdown: Markdown escapes would show as "\|" inside the link.
    safe_title = html.escape(clean_title(title))
    raw_url = str(url).strip()
    parsed = urlparse(raw_url)
    safe_url = raw_url if parsed.scheme in {"http", "https"} else "#"
    return f'<a href="{html.escape(safe_url)}" target="_blank" rel="noopener noreferrer">{safe_title}</a>'


def format_feedback_link(event_id, title):
    if not FEEDBACK_FORM_URL:
        return ""
    safe_title = sanitize_title(title)
    event_id = str(event_id).strip()
    url = f"{FEEDBACK_FORM_URL}?event_id={quote_plus(event_id)}" f"&title={quote_plus(safe_title)}"
    return f'<a href="{html.escape(url)}" target="_blank" rel="noopener noreferrer">Feedback</a>'


# -------------------
# API Call
# -------------------
def gql_request(query, variables):
    """Call Meetup, retrying failures. Problems go to the log, not the page: the
    error text can hold internal details, and main() tells visitors what they need."""
    headers = {"Content-Type": "application/json"}
    if MEETUP_TOKEN:
        headers["Authorization"] = f"Bearer {MEETUP_TOKEN}"

    for attempt in range(MAX_RETRIES):
        try:
            r = requests.post(
                API_URL,
                headers=headers,
                json={"query": query, "variables": variables},
                timeout=REQUEST_TIMEOUT,
            )
            r.raise_for_status()
            payload = r.json()
            if payload.get("errors"):
                logger.warning(
                    "Meetup GraphQL returned errors: %s",
                    payload["errors"][0].get("message", "Unknown error"),
                )
            return payload
        except requests.exceptions.HTTPError as e:
            status_code = getattr(e.response, "status_code", None)
            retry_after = None
            if getattr(e, "response", None) is not None:
                retry_after = e.response.headers.get("Retry-After")
            if status_code == 429:
                wait_seconds = int(retry_after) if str(retry_after).isdigit() else 10
                logger.warning("Meetup rate limit hit. Waiting %s seconds.", wait_seconds)
                time_module.sleep(wait_seconds)
            if attempt < MAX_RETRIES - 1:
                backoff = RETRY_BASE_SECONDS * (2**attempt) + random.uniform(0, 0.35)
                logger.warning(
                    "API request failed with HTTP %s. retry_in=%.2fs", status_code, backoff
                )
                time_module.sleep(backoff)
            else:
                raise
        except requests.exceptions.RequestException as e:
            if attempt < MAX_RETRIES - 1:
                backoff = RETRY_BASE_SECONDS * (2**attempt) + random.uniform(0, 0.35)
                logger.warning("API request exception. retry_in=%.2fs error=%s", backoff, e)
                time_module.sleep(backoff)
            else:
                raise


def group_node(payload):
    return payload.get("data", {}).get("groupByUrlname") or {}


# -------------------
# Pagination
# -------------------
def gql_paginated(query, urlname, page_size):
    all_edges = []
    has_next_page = True
    after = None

    while has_next_page:
        variables = {"urlname": urlname, "first": page_size}
        if after:
            variables["after"] = after
        data = gql_request(query, variables)
        events = group_node(data).get("events", {})
        edges = events.get("edges", [])
        all_edges.extend(edges)
        page_info = events.get("pageInfo", {})
        has_next_page = page_info.get("hasNextPage", False)
        after = page_info.get("endCursor", None)
    return all_edges


# -------------------
# Data Loader
# -------------------
@st.cache_data(ttl=900, show_spinner=False)
def load_data(urlname):
    # --- Upcoming ---
    up_data = gql_request(QUERY_UPCOMING, {"urlname": urlname, "first": 20})
    up_edges = group_node(up_data).get("events", {}).get("edges", [])

    now_ts = pd.Timestamp.now(tz="utc")
    upcoming_rows = []
    past_from_upcoming = []
    for e in up_edges:
        dt_str = e["node"].get("dateTime")
        event_dt = pd.to_datetime(dt_str, errors="coerce")
        if pd.isna(event_dt):
            continue
        if event_dt.tzinfo is None:
            event_dt = event_dt.tz_localize("utc")
        else:
            event_dt = event_dt.tz_convert("utc")
        if event_dt < now_ts:
            past_from_upcoming.append(
                {
                    "Event ID": e["node"]["id"],
                    "Event Title": e["node"]["title"],
                    "Date and Time": e["node"]["dateTime"],
                    "Event URL": e["node"]["eventUrl"],
                    "Online?": e["node"].get("eventType") in ("ONLINE", "HYBRID"),
                    "No. of Attendees": (e["node"].get("rsvps") or {}).get("yesCount"),
                    "Speakers": format_speakers(e["node"].get("speakerDetails")),
                }
            )
            continue
        upcoming_rows.append(
            {
                "Event ID": e["node"]["id"],
                "Event Title": e["node"]["title"],
                "Date and Time": e["node"]["dateTime"],
                "Event URL": e["node"]["eventUrl"],
                "Online?": e["node"].get("eventType") in ("ONLINE", "HYBRID"),
                "Speakers": format_speakers(e["node"].get("speakerDetails")),
            }
        )
    df_up = (
        pd.DataFrame(upcoming_rows)
        if upcoming_rows
        else pd.DataFrame(
            columns=["Event ID", "Event Title", "Date and Time", "Event URL", "Online?", "Speakers"]
        )
    )

    # --- Past ---
    past_edges = gql_paginated(QUERY_PAST, urlname, page_size=100)

    df_past = (
        pd.DataFrame(
            [
                {
                    "Event ID": e["node"]["id"],
                    "Event Title": e["node"]["title"],
                    "Date and Time": e["node"]["dateTime"],
                    "Event URL": e["node"]["eventUrl"],
                    "Online?": e["node"].get("eventType") in ("ONLINE", "HYBRID"),
                    "No. of Attendees": (e["node"].get("rsvps") or {}).get("yesCount"),
                    "Speakers": format_speakers(e["node"].get("speakerDetails")),
                }
                for e in past_edges
            ]
        )
        if past_edges
        else pd.DataFrame(
            columns=[
                "Event ID",
                "Event Title",
                "Date and Time",
                "Event URL",
                "Online?",
                "No. of Attendees",
                "Speakers",
            ]
        )
    )

    if past_from_upcoming:
        df_past = pd.concat([df_past, pd.DataFrame(past_from_upcoming)], ignore_index=True)
        df_past = df_past.drop_duplicates(subset=["Event ID"], keep="first")

    return df_up, df_past


# -------------------
# Safe Metric Helper
# -------------------
def _get_s3_client():
    if not SNAPSHOT_S3_BUCKET:
        return None
    try:
        import boto3

        return boto3.client("s3")
    except Exception as e:
        logger.warning("Unable to initialize S3 client for snapshots: %s", e)
        return None


def save_snapshot(df_up, df_past, member_count):
    payload = {
        "saved_at": pd.Timestamp.now(tz="UTC").isoformat(),
        "member_count": int(member_count or 0),
        "upcoming": df_up.to_dict(orient="records"),
        "past": df_past.to_dict(orient="records"),
    }
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if SNAPSHOT_BACKEND == "s3":
        s3 = _get_s3_client()
        if s3 is not None:
            s3.put_object(
                Bucket=SNAPSHOT_S3_BUCKET,
                Key=SNAPSHOT_S3_KEY,
                Body=encoded,
                ContentType="application/json",
            )
            return
        logger.warning("S3 snapshot backend requested but unavailable. Falling back to file.")

    if _is_sqlite_path(SNAPSHOT_PATH):
        _save_snapshot_to_sqlite(SNAPSHOT_PATH, payload)
        # Zero means Meetup did not report a count; don't record it as a drop.
        if payload["member_count"] > 0:
            record_member_count(SNAPSHOT_PATH, payload["member_count"], payload["saved_at"])
        return

    directory = os.path.dirname(SNAPSHOT_PATH)
    if directory:
        os.makedirs(directory, exist_ok=True)
    tmp_path = f"{SNAPSHOT_PATH}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        f.write(encoded.decode("utf-8"))
    os.replace(tmp_path, SNAPSHOT_PATH)


def load_snapshot():
    payload = None
    if SNAPSHOT_BACKEND == "s3":
        s3 = _get_s3_client()
        if s3 is not None:
            try:
                response = s3.get_object(Bucket=SNAPSHOT_S3_BUCKET, Key=SNAPSHOT_S3_KEY)
                payload = json.loads(response["Body"].read().decode("utf-8"))
            except Exception as e:
                logger.warning("Unable to load S3 snapshot: %s", e)

    if payload is None:
        if _is_sqlite_path(SNAPSHOT_PATH):
            payload = _load_snapshot_from_sqlite(SNAPSHOT_PATH)
        if payload is None:
            if not os.path.exists(SNAPSHOT_PATH):
                return None
            with open(SNAPSHOT_PATH, encoding="utf-8") as f:
                payload = json.load(f)

    df_up = pd.DataFrame(payload.get("upcoming", []))
    df_past = pd.DataFrame(payload.get("past", []))
    return {
        "df_up": df_up,
        "df_past": df_past,
        "member_count": int(payload.get("member_count", 0)),
        "saved_at": payload.get("saved_at"),
    }


def check_data_quality(df_up, df_past, member_count) -> list[data_quality.Issue]:
    """Check a live fetch against the saved snapshot and log what is wrong."""
    try:
        previous = load_snapshot()
    except Exception as e:
        logger.warning("Unable to load the saved snapshot for comparison: %s", e)
        previous = None
    issues = data_quality.check_refresh(df_up, df_past, member_count, previous)
    for issue in issues:
        log = logger.error if issue.level == data_quality.ERROR else logger.warning
        log("Data quality %s: %s", issue.level, issue.message)
    return issues


def fetch_live_dashboard(urlname) -> dict[str, Any]:
    """Fetch from Meetup and save the snapshot if the data passes its checks.

    Raises when Meetup cannot be read.
    """
    overrides = load_speaker_overrides(SPEAKER_OVERRIDES_PATH)
    df_up, df_past = load_data(urlname)
    df_up = normalize_speaker_column(df_up)
    df_past = normalize_speaker_column(df_past)
    df_past, override_count = apply_missing_speaker_overrides(df_past, overrides)
    member_data = gql_request(QUERY_MEMBERS, {"urlname": urlname})
    member_count = group_node(member_data).get("stats", {}).get("memberCounts", {}).get("all", 0)
    quality_issues = check_data_quality(df_up, df_past, member_count)
    if data_quality.has_errors(quality_issues):
        logger.error("Snapshot not saved: the fetched data failed its quality checks.")
    else:
        try:
            save_snapshot(df_up, df_past, member_count)
        except Exception as snapshot_error:
            logger.warning("Snapshot save failed: %s", snapshot_error)
    return {
        "df_up": df_up,
        "df_past": df_past,
        "member_count": int(member_count or 0),
        "source": "Live API",
        "saved_at": pd.Timestamp.now(tz="UTC").isoformat(),
        "override_count": override_count,
        "quality_issues": quality_issues,
    }


def _snapshot_dashboard(snapshot, source) -> dict[str, Any]:
    overrides = load_speaker_overrides(SPEAKER_OVERRIDES_PATH)
    df_past, override_count = apply_missing_speaker_overrides(
        normalize_speaker_column(snapshot["df_past"]), overrides
    )
    return {
        "df_up": normalize_speaker_column(snapshot["df_up"]),
        "df_past": df_past,
        "member_count": snapshot["member_count"],
        "source": source,
        "saved_at": snapshot["saved_at"],
        "override_count": override_count,
    }


# Short, so pages soon pick up a snapshot written by the daily job, which runs in
# its own process.
@st.cache_data(ttl=300, show_spinner=False)
def _saved_dashboard() -> dict[str, Any] | None:
    try:
        snapshot = load_snapshot()
    except Exception as e:
        logger.warning("Unable to load the saved snapshot: %s", e)
        return None
    return _snapshot_dashboard(snapshot, SAVED_SOURCE) if snapshot else None


@dataclass
class _RefreshState:
    """The background refresh of this server process, shared by every visitor."""

    running: bool = False
    attempted_at: float | None = None
    failed: bool = False


_refresh_state = _RefreshState()
_refresh_lock = threading.Lock()


def _age_seconds(saved_at) -> float:
    saved = pd.to_datetime(saved_at, errors="coerce", utc=True)
    if pd.isna(saved):
        return float("inf")
    return float((pd.Timestamp.now(tz="UTC") - saved).total_seconds())


def _refresh_snapshot(urlname) -> None:
    failed = True
    try:
        failed = data_quality.has_errors(fetch_live_dashboard(urlname)["quality_issues"])
        _saved_dashboard.clear()
    except Exception as e:
        logger.warning("Background refresh failed; still showing the saved data: %s", e)
    finally:
        with _refresh_lock:
            _refresh_state.running = False
            _refresh_state.failed = failed


def start_background_refresh(urlname, saved_at) -> threading.Thread | None:
    """Refresh the snapshot without holding up the page, if it is due.

    Due means the first visit after the server starts, a snapshot older than
    ``DATA_TTL_SECONDS``, or a retry after a failed refresh. Attempts are at least
    ``REFRESH_RETRY_SECONDS`` apart, and only one runs at a time.
    """
    age = _age_seconds(saved_at)
    now = time_module.monotonic()
    with _refresh_lock:
        state = _refresh_state
        if state.running or age < REFRESH_RETRY_SECONDS:
            return None
        if state.attempted_at is not None:
            if now - state.attempted_at < REFRESH_RETRY_SECONDS:
                return None
            if not state.failed and age < DATA_TTL_SECONDS:
                return None
        state.running = True
        state.attempted_at = now
    thread = threading.Thread(
        target=_refresh_snapshot, args=(urlname,), name="meetup-refresh", daemon=True
    )
    thread.start()
    return thread


def load_dashboard_data(urlname) -> dict[str, Any]:
    """Return the saved Meetup data at once and refresh it in the background.

    Only the very first visit, with nothing saved yet, waits for Meetup.
    """
    saved = _saved_dashboard()
    if saved is None:
        return cast(dict[str, Any], get_dashboard_data(urlname))
    start_background_refresh(urlname, saved["saved_at"])
    if _refresh_state.failed and _age_seconds(saved["saved_at"]) >= DATA_TTL_SECONDS:
        saved["source"] = "Snapshot fallback"
    return saved


@st.cache_data(ttl=DATA_TTL_SECONDS, show_spinner=False)
def get_dashboard_data(urlname):
    """Fetch live data now, falling back to the snapshot. Used by the daily job."""
    try:
        return fetch_live_dashboard(urlname)
    except Exception as e:
        logger.error("Live Meetup data could not be loaded: %s", e)
        snapshot = load_snapshot()
        if snapshot:
            return _snapshot_dashboard(snapshot, "Snapshot fallback")
        logger.error("No saved snapshot to fall back on. Check MEETUP_TOKEN and SNAPSHOT_PATH.")
        return {
            "df_up": pd.DataFrame(
                columns=[
                    "Event ID",
                    "Event Title",
                    "Date and Time",
                    "Event URL",
                    "Online?",
                    "Speakers",
                ]
            ),
            "df_past": pd.DataFrame(
                columns=[
                    "Event ID",
                    "Event Title",
                    "Date and Time",
                    "Event URL",
                    "Online?",
                    "No. of Attendees",
                    "Speakers",
                ]
            ),
            "member_count": 0,
            "source": "Unavailable",
            "saved_at": None,
            "override_count": 0,
        }


def _render_google_sign_out(key: str) -> None:
    email = st.user.to_dict().get("email")
    st.caption(f"Signed in as {email}." if email else "Signed in with Google.")
    if st.button("Sign out", key=key):
        st.logout()


def _render_feedback_sign_out():
    _render_google_sign_out("feedback_sign_out")


_FEEDBACK_VERSION_KEY = "feedback_form_version"


def feedback_field_key(field: str, version: int = 0) -> str:
    """Widget key of a rating form field. The version goes up after each saved rating,
    so the next one starts with empty fields instead of the last comment and stars."""
    return f"feedback_{field}_{version}"


def render_feedback_submission(feedback_df, df_up, df_past):
    event_list = df_past.copy()
    event_list = event_list.dropna(subset=["Event ID", "Event Title"]).copy()
    event_list["Event ID"] = event_list["Event ID"].astype(str).str.strip()
    event_list["Event Title"] = event_list["Event Title"].apply(sanitize_title)
    event_map = {
        row["Event ID"]: row["Event Title"]
        for _, row in event_list.drop_duplicates(subset=["Event ID"]).iterrows()
    }

    ratings = pd.Series(dtype=float)
    if feedback_df is not None and not feedback_df.empty:
        ratings = pd.to_numeric(feedback_df["rating"], errors="coerce").dropna()

    page = st.session_state.get("DEP_PAGE", "all")
    with st.expander("Submit feedback for an event", expanded=page == "feedback"):
        if st.session_state.pop("feedback_saved", False):
            st.success("Thank you! Your feedback has been recorded.")
        if not ratings.empty:
            total_ratings = len(ratings)
            st.markdown(
                f"<div style='margin-bottom:8px;'>Existing feedback: {total_ratings} rating{'s' if total_ratings != 1 else ''} submitted, average score {ratings.mean():.1f}</div>",
                unsafe_allow_html=True,
            )

        if not _oidc_configured():
            st.info("Rating events needs Google sign-in, which is not set up on this site yet.")
            return
        rater = current_rater_key()
        if rater is None:
            if st.user.to_dict().get("is_logged_in"):
                st.warning("Your sign-in did not provide an account ID, so ratings can't be saved.")
                _render_feedback_sign_out()
                return
            st.caption("Sign in with Google to rate events. Each person can rate an event once.")
            remember_sign_in_page()
            if st.button("Sign in with Google to rate", key="feedback_sign_in"):
                st.login()
            return

        # Moderator sign-out lives on the Admin page, which may be in password mode,
        # so attendees get their own way to sign out here.
        _render_feedback_sign_out()

        already_rated = rated_event_ids(feedback_df, rater)
        open_events = [event_id for event_id in event_map if event_id not in already_rated]
        if already_rated:
            st.caption(
                f"You have rated {len(already_rated)} event{'s' if len(already_rated) != 1 else ''}."
            )
        if not open_events:
            st.info("You have rated every past event. Thank you!")
            return

        star_options = [
            "⭐☆☆☆☆ (1)",
            "⭐⭐☆☆☆ (2)",
            "⭐⭐⭐☆☆ (3)",
            "⭐⭐⭐⭐☆ (4)",
            "⭐⭐⭐⭐⭐ (5)",
        ]
        version = int(st.session_state.get(_FEEDBACK_VERSION_KEY, 0))
        with st.form("feedback_form"):
            selected_event = st.selectbox(
                "Choose event to rate",
                options=[None, *open_events],
                format_func=lambda event_id: (
                    "-- Select event --" if event_id is None else event_map[event_id]
                ),
                index=0,
                key=feedback_field_key("event", version),
            )
            selected_rating = st.selectbox(
                "Rating",
                options=star_options,
                index=4,
                key=feedback_field_key("rating", version),
            )
            comment = st.text_area(
                "Comments (optional)", key=feedback_field_key("comment", version)
            )
            submit_feedback = st.form_submit_button("Submit feedback")

        if not submit_feedback:
            return
        if selected_event is None:
            st.warning("Please select an event before submitting feedback.")
            return
        try:
            result = save_feedback(
                FEEDBACK_DATA_PATH,
                {
                    "event_id": selected_event,
                    "event_title": event_map.get(selected_event, ""),
                    "rating": selected_rating.count("⭐"),
                    "comment": comment,
                    "submitted_at": datetime.now(UTC).isoformat(),
                    "rater_key": rater,
                },
            )
        except (FeedbackStorageError, OSError, sqlite3.Error):
            logger.exception("Unable to save feedback to %s", FEEDBACK_DATA_PATH)
            st.error("Your feedback could not be saved. Please try again later.")
            return
        if result is SaveResult.ALREADY_RATED:
            st.warning("You have already rated this event. Each person can rate an event once.")
            return
        st.session_state[_FEEDBACK_VERSION_KEY] = version + 1
        st.session_state["feedback_saved"] = True
        st.rerun()


CALENDAR_VIEWS = ("Month Grid", "List")
CALENDAR_MONTHS_AHEAD = 12


def calendar_month_options(event_dates, today):
    """Months the calendar can show, oldest first, as "YYYY-MM" strings.

    The range runs from the earliest event (or this month) to a year ahead, so
    the whole archive and every bookable month are one pick away.
    """
    this_month = pd.Period(today, freq="M")
    first = this_month
    dates = pd.to_datetime(pd.Series(event_dates), errors="coerce").dropna()
    if not dates.empty:
        first = min(first, pd.Period(dates.min(), freq="M"))
    last = this_month + CALENDAR_MONTHS_AHEAD
    if not dates.empty:
        last = max(last, pd.Period(dates.max(), freq="M"))
    return [str(period) for period in pd.period_range(first, last, freq="M")]


def _format_calendar_month(value):
    return pd.Period(value, freq="M").strftime("%B %Y")


def render_community_calendar_section(feedback_df, df_up, df_past, narrow_viewport=False):
    st.markdown('<div id="calendar"></div>', unsafe_allow_html=True)
    st.subheader("DEP Community Calendar")

    calendar_data = pd.concat(
        [
            df_up.assign(Type="Upcoming") if not df_up.empty else df_up,
            df_past.assign(Type="Past") if not df_past.empty else df_past,
        ],
        ignore_index=True,
    )
    calendar_data["Date and Time"] = pd.to_datetime(
        calendar_data.get("Date and Time"), errors="coerce"
    )
    calendar_data = calendar_data.dropna(subset=["Date and Time"]).sort_values("Date and Time")
    booking_events = pd.concat([df_up, df_past], ignore_index=True)

    if calendar_data.empty:
        st.info("No events available to render the calendar yet.")
        render_booking_section(booking_events)
        return

    today = event_today()
    month_options = calendar_month_options(calendar_data["Date and Time"], today)
    this_month = str(pd.Period(today, freq="M"))

    # One row of controls keeps the grid near the top of the page, even on a phone.
    controls = st.container(horizontal=True, vertical_alignment="bottom", key="calendar_controls")
    with controls:
        month_value = st.selectbox(
            "Month",
            options=month_options,
            index=month_options.index(this_month),
            format_func=_format_calendar_month,
            key="calendar_month",
            width=170,
        )
        view_mode = st.segmented_control(
            "View",
            options=CALENDAR_VIEWS,
            default=CALENDAR_VIEWS[0],
            key="calendar_view",
        )
    period = pd.Period(month_value, freq="M")

    # Booking dates exist only in the grid, so it stays the default on every
    # screen; deselecting the segmented control falls back to it as well.
    calendar_col, booking_col = st.columns([3, 2], gap="large")
    with calendar_col:
        if view_mode == "List":
            render_monthly_calendar(
                calendar_data,
                period.year,
                period.month,
                feedback_df=feedback_df,
                view_mode="list",
            )
        else:
            render_calendar_booking_grid(
                calendar_data,
                calendar_data,
                period.year,
                period.month,
                feedback_df=feedback_df,
                narrow_viewport=narrow_viewport,
            )
    with booking_col:
        render_booking_section(booking_events)


def render_booking_section(events_df):
    st.markdown("#### Request a speaker slot")
    st.caption(
        "Pick a green, underlined date on the calendar to open the booking form. "
        "Hover over an event day to see its sessions."
    )

    modal_date_raw = st.session_state.get("cal_modal_date")
    booking_saved = st.session_state.get("booking_request_saved", False)
    if booking_saved and not modal_date_raw:
        st.session_state.pop("booking_request_saved", None)
        st.success("Booking request saved.")

    if not modal_date_raw:
        st.info("Tap the underlined date to request a speaker slot.")
        return

    try:
        modal_date = pd.to_datetime(modal_date_raw).date()
    except (TypeError, ValueError):
        modal_date = None

    if not modal_date:
        st.warning("The selected booking date is invalid. Please choose another open date.")
        return

    if modal_date < event_today():
        st.warning("That date has passed. Please choose a green date.")
        return

    st.markdown(f"### Booking request for {modal_date.strftime('%B %d, %Y')}")
    _render_booking_modal(events_df, default_date=modal_date)


SPONSOR_FORM = "sponsor_request_form"
_SPONSOR_SAVED_KEY = "sponsor_request_saved"
_SPONSOR_VERSION_KEY = "sponsor_form_version"


def sponsor_field_key(field: str, version: int = 0) -> str:
    """Widget key for a sponsor form field.

    The version goes up after each sent request, so the next form is drawn with
    new, empty fields. Clearing the old keys is not enough: the browser sends the
    previous values back.
    """
    return f"{SPONSOR_FORM}_{version}_{field}"


ANY_UPCOMING_EVENT = "Any upcoming event"


def _upcoming_event_choices(df_up) -> dict[str, dict[str, str]]:
    """Form labels for upcoming events, soonest first, with "any event" at the top."""
    choices: dict[str, dict[str, str]] = {ANY_UPCOMING_EVENT: {}}
    if df_up is None or df_up.empty:
        return choices
    events = df_up.copy()
    events["when"] = pd.to_datetime(events["Date and Time"], errors="coerce")
    for _, row in events.sort_values("when").iterrows():
        title = clean_title(row.get("Event Title", ""))
        if not title:
            continue
        day = row["when"].strftime("%b %d, %Y") if pd.notna(row["when"]) else "date TBA"
        choices[f"{title} ({day})"] = {
            "event_id": str(row.get("Event ID") or ""),
            "event_title": title,
            "event_datetime": str(row.get("Date and Time") or ""),
        }
    return choices


def _render_sponsor_sign_in() -> None:
    """Shown instead of the sponsor form to visitors who are not signed in."""
    if not _oidc_configured():
        st.info(
            "Sponsor requests need Google sign-in, which is not set up on this site yet. "
            "Please contact an organizer through Meetup in the meantime."
        )
        return
    if st.user.to_dict().get("is_logged_in"):
        st.warning(
            "Your Google sign-in did not share an email address, so a sponsor request "
            "can't be saved. Please contact an organizer instead."
        )
        _render_google_sign_out("sponsor_sign_out")
        return
    st.caption("Sign in with Google to send a sponsor request. Organizers will reply by email.")
    remember_sign_in_page()
    if st.button("Sign in with Google to sponsor", key="sponsor_sign_in"):
        st.login()


def render_sponsor_page(df_up) -> None:
    st.subheader("Sponsor an event")
    st.markdown(
        "DEP events are free and run by volunteers. Organisations help by hosting us, "
        "feeding attendees, giving prizes or swag, funding costs, or lending speakers and "
        "mentors. Tell us what you can offer, for a specific event or any upcoming one, "
        "and an organizer will reply by email."
    )
    sponsor = current_booker()
    if sponsor is None:
        _render_sponsor_sign_in()
        return
    _render_google_sign_out("sponsor_sign_out")

    if st.session_state.pop(_SPONSOR_SAVED_KEY, False):
        st.success("Thank you! Your sponsor request was sent. Organizers will reply by email.")

    requests_df = sponsors.load_sponsor_requests(EVENT_BOOKINGS_PATH)
    pending = sponsors.pending_request_count(requests_df, sponsor["key"])
    if pending >= sponsors.MAX_PENDING_SPONSOR_REQUESTS:
        st.info(
            f"You have {pending} sponsor requests waiting for a reply, the most allowed at "
            "once. You can send another after organizers respond."
        )
        return

    version = int(st.session_state.get(_SPONSOR_VERSION_KEY, 0))

    def key(field: str) -> str:
        return sponsor_field_key(field, version)

    choices = _upcoming_event_choices(df_up)
    st.session_state.setdefault(key("contact"), sponsor["name"])
    with st.form(SPONSOR_FORM, clear_on_submit=False):
        event_label = st.selectbox("Event", list(choices), key=key("event"))
        organisation = st.text_input(
            "Organisation",
            max_chars=sponsors.MAX_LENGTHS["organisation"],
            key=key("organisation"),
        )
        contact_name = st.text_input(
            "Contact name",
            max_chars=sponsors.MAX_LENGTHS["contact_name"],
            key=key("contact"),
        )
        st.text_input(
            "Email (from your Google account; private, used for organizer contact only)",
            value=sponsor["email"],
            disabled=True,
            key=key("google_email"),
        )
        offers = st.multiselect("What you can offer", sponsors.OFFER_OPTIONS, key=key("offers"))
        message = st.text_area(
            "Message (optional)",
            max_chars=sponsors.MAX_LENGTHS["message"],
            help="Details such as venue capacity, budget, or what you'd like in return.",
            key=key("message"),
        )
        submitted = st.form_submit_button("Send sponsor request")

    if not submitted:
        return
    record = {
        **choices.get(event_label, {}),
        "organisation": organisation,
        "contact_name": contact_name,
        "email": sponsor["email"],
        "offers": offers,
        "message": message,
        "submitted_at": datetime.now(UTC).isoformat(),
        "requester_key": sponsor["key"],
    }
    problems = sponsors.validate_request(record)
    if problems:
        for problem in problems:
            st.warning(problem)
        return
    try:
        sponsors.save_sponsor_request(EVENT_BOOKINGS_PATH, record)
    except sponsors.SponsorStorageError:
        logger.warning("Sponsor request not saved: EVENT_BOOKINGS_PATH is not a SQLite file")
        st.error("Sponsor requests can't be saved on this site right now. Please try again later.")
        return
    site = _site_url()
    send_booking_emails(
        notifications.new_sponsor_request_emails(
            {**record, "offers": "; ".join(sponsors.clean_offers(offers))},
            MODERATOR_EMAILS,
            f"{site}/Admin" if site else "",
        )
    )
    st.session_state[_SPONSOR_VERSION_KEY] = version + 1
    st.session_state[_SPONSOR_SAVED_KEY] = True
    st.rerun()


def render_admin_sponsor_requests() -> None:
    st.subheader("Sponsor requests")
    requests_df = sponsors.load_sponsor_requests(EVENT_BOOKINGS_PATH)
    if requests_df.empty:
        st.info("No sponsor requests yet.")
        return
    new_count = int((requests_df["status"] == sponsors.NEW_STATUS).sum())
    st.caption(
        f"{len(requests_df)} request(s), {new_count} new. Reply to the sponsor by email, "
        "then record the outcome here."
    )
    actor = current_moderator() or ""
    with st.form("admin_sponsor_form"):
        chosen: dict[int, str] = {}
        for _, request in requests_df.iterrows():
            request_id = int(request["id"])
            status = str(request["status"]).strip() or sponsors.NEW_STATUS
            event = str(request["event_title"] or "").strip() or ANY_UPCOMING_EVENT
            label = f"{clean_title(request['organisation'])} — {clean_title(event)} [{status}]"
            with st.expander(label, expanded=status == sponsors.NEW_STATUS):
                updated_by = str(request["updated_by"] or "").strip()
                last_change = f"{request['updated_at']} by {updated_by}" if updated_by else "None"
                st.markdown(
                    f"**Contact:** {sanitize_title(request['contact_name'])}  \n"
                    f"**Email:** {sanitize_title(request['email'])}  \n"
                    f"**Event:** {sanitize_title(event)}  \n"
                    f"**Offering:** {sanitize_title(request['offers']) or 'See message'}  \n"
                    f"**Submitted:** {request['submitted_at']}  \n"
                    f"**Last status change:** {last_change}"
                )
                st.text(str(request["message"] or "").strip() or "No message.")
                options = list(sponsors.STATUSES)
                if status not in options:
                    options.insert(0, status)
                chosen[request_id] = st.selectbox(
                    "Status",
                    options,
                    index=options.index(status),
                    key=f"admin_sponsor_status_{request_id}",
                )
        save = st.form_submit_button("Save sponsor updates")
    if not save:
        return
    changed = 0
    for request_id, status in chosen.items():
        if status in sponsors.STATUSES and sponsors.update_status(
            EVENT_BOOKINGS_PATH, request_id, status, updated_by=actor
        ):
            changed += 1
    if changed:
        st.success(f"Saved {changed} sponsor status update(s).")
        safe_rerun()
    else:
        st.info("No status changes were made.")


def _status_change_emails(before, after) -> list[notifications.Email | None]:
    """One email per request whose status the moderator just changed."""
    emails: list[notifications.Email | None] = []
    for index in after.index:
        if index not in before.index:
            continue
        old = str(before.loc[index, "status"]).strip().casefold()
        new = str(after.loc[index, "status"]).strip()
        if new.casefold() != old:
            emails.append(notifications.booking_status_email(after.loc[index].to_dict(), new))
    return emails


def _booking_email_caption() -> str:
    if not EMAIL_SETTINGS.enabled:
        return (
            "Booking emails are off. Set SMTP_USERNAME and SMTP_PASSWORD (Gmail app password) "
            "or MAILJET_API_KEY and MAILJET_SECRET_KEY to turn them on."
        )
    sender = "Mailjet" if EMAIL_SETTINGS.provider == "mailjet" else "SMTP"
    return (
        f"Booking emails are on ({sender}). Moderators are emailed about new requests, and "
        "speakers get a confirmation and an email when their request's status changes."
    )


def render_admin_booking_page(bookings_df):
    st.subheader("Moderator dashboard")
    st.markdown(
        "Use this page to review speaker booking requests and update request status. "
        "Changes are saved back to the booking storage file."
    )
    st.caption(_booking_email_caption())

    if bookings_df is None or bookings_df.empty:
        st.info("No booking requests have been submitted yet.")
        return

    status_options = ["Requested", "Approved", "Confirmed", "Cancelled", "Tentative"]
    status_lookup = {status.casefold(): status for status in status_options}

    actor = current_moderator() or ""
    all_bookings = bookings_df.copy()
    status_filter = st.selectbox(
        "Filter by status",
        options=["All"] + status_options,
        index=0,
    )

    visible_bookings = all_bookings
    if status_filter != "All":
        visible_bookings = all_bookings[
            all_bookings["status"].astype(str).str.strip().str.casefold()
            == status_filter.casefold()
        ].copy()

    if visible_bookings.empty:
        st.info("No booking requests match the selected filter.")
        return

    with st.form("admin_booking_form"):
        changed = False
        st.markdown(f"**{len(visible_bookings)} booking request(s)** currently visible.")

        for index, booking in visible_bookings.iterrows():
            requested_dt = booking.get("requested_datetime", "")
            duration = int(booking.get("duration_minutes") or DEFAULT_EVENT_DURATION_MINUTES)
            speaker_name = str(booking.get("speaker_name", "")).strip() or "Unknown speaker"
            talk_title = str(booking.get("talk_title", "")).strip() or "Untitled talk"
            submitted_at = booking.get("submitted_at", "")
            current_status = str(booking.get("status", "Requested")).strip() or "Requested"
            current_status_label = status_lookup.get(current_status.casefold(), "Requested")
            row_status_options = status_options
            if current_status.casefold() not in status_lookup:
                row_status_options = [current_status] + status_options
                current_status_label = current_status
            updated_by = str(booking.get("updated_by", "") or "").strip()
            last_change = (
                f"{booking.get('updated_at', '')} by {updated_by}" if updated_by else "None"
            )
            expander_label = f"{speaker_name} — {talk_title} [{current_status}]"
            with st.expander(expander_label, expanded=False):
                st.write(
                    f"**Requested:** {_display_timestamp(requested_dt, duration)}  \n"
                    f"**Email:** {booking.get('email', '')}  \n"
                    f"**Duration:** {duration} minutes  \n"
                    f"**Format:** {booking.get('preferred_format', '')}  \n"
                    f"**Submitted:** {submitted_at}  \n"
                    f"**Last status change:** {last_change}  \n"
                    f"**Notes:** {booking.get('availability_notes', '') or 'None'}  \n"
                    f"**Talk summary:** {booking.get('talk_summary', '') or 'None'}"
                )
                status_key = f"admin_status_{index}"
                selected_status = st.selectbox(
                    "Status",
                    options=row_status_options,
                    index=row_status_options.index(current_status_label),
                    key=status_key,
                )
                all_bookings, row_changed = update_event_booking_status(
                    all_bookings, index, selected_status, updated_by=actor
                )
                changed = changed or row_changed

        submit = st.form_submit_button("Save booking updates")

    if submit:
        if changed:
            save_event_bookings(EVENT_BOOKINGS_PATH, all_bookings)
            send_booking_emails(_status_change_emails(bookings_df, all_bookings))
            st.success("Booking request status updates saved.")
            safe_rerun()
        else:
            st.info("No status changes were made.")


# -------------------
# Main App
# -------------------
file_path = os.path.join(ROOT_DIR, "assets", "dep_logo.png")
try:
    with open(file_path, "rb") as f:
        data = f.read()
    logo = base64.b64encode(data).decode()
except OSError as e:
    logger.warning("Logo load failed from %s: %s", file_path, e)
    logo = ""
logo_html = f'<img src="data:image/png;base64,{logo}" class="header-logo">' if logo else ""


def render_header_nav() -> None:
    """The site menu, in line with the title. Text links only, no icons."""
    if not st.session_state.get(NAV_ENABLED_KEY):
        return
    with st.container(
        key="dep_nav",
        horizontal=True,
        horizontal_alignment="right",
        vertical_alignment="center",
        gap="small",
        width="stretch",
    ):
        for item in NAV_ITEMS:
            if isinstance(item, NavGroup):
                with st.popover(item.title, type="tertiary"):
                    for page in item.pages:
                        st.page_link(page.path, label=page.title)
            else:
                st.page_link(item.path, label=item.title)


MEETUP_GROUP_URL = f"https://www.meetup.com/{URLNAME}/"
DEP_WEBSITE_URL = "https://dataengineering.ph/"
UPCOMING_TAB = "Upcoming Events"
PAST_TAB = "Past Events"
# Opens the DEP website in a new tab, so the hub stays open behind it.
DEP_WEBSITE_LINK_ATTRS = f'href="{DEP_WEBSITE_URL}" target="_blank" rel="noopener noreferrer"'

# What each page is for, shown on the landing page. Keep in step with NAV_ITEMS.
HUB_SECTIONS: tuple[tuple[str, str, str], ...] = (
    (
        "views/01_Events.py",
        "Events",
        "Every DEP event, upcoming and past, filterable by series, with links to Meetup.",
    ),
    (
        "views/02_Booking_Calendar.py",
        "Booking Calendar",
        "See which dates are open and request a speaking slot. Moderators review each request.",
    ),
    (
        "views/03_Feedback.py",
        "Feedback",
        "Rate the events you joined, once per event, after signing in with Google.",
    ),
    (
        "views/04_Insights.py",
        "Insights",
        "How DEP is trending, which series are growing or fading, what draws a crowd "
        "and who's speaking.",
    ),
    (
        "views/05_Sponsor.py",
        "Sponsor",
        "Offer a venue, food, prizes, swag, funding or mentors for an upcoming event.",
    ),
)


def nav_link(path: str, label: str, **kwargs: Any) -> None:
    """A page link, left out when the page runs without the site navigation."""
    if st.session_state.get(NAV_ENABLED_KEY):
        st.page_link(path, label=label, **kwargs)


def _event_date(row) -> str:
    when = pd.to_datetime(row.get("Date and Time"), errors="coerce")
    return "" if pd.isna(when) else when.strftime("%b %d, %Y")


def render_home_highlights(df_past, speaker_aliases) -> None:
    """Recent highlights from Insights, so the home page leads with what's new."""
    events = insights.prepare_events(df_past)
    if events.empty:
        return
    window = insights.make_window(insights.HOME_WINDOW_MONTHS)
    highlights = insights.home_highlights(
        events, speaker_appearances(df_past, speaker_aliases), window
    )
    st.subheader("Lately at DEP")
    st.caption(
        f"The {window.label()}, compared with the {window.months} months before. "
        "RSVPs are people who said they would go."
    )
    cols = st.columns(len(highlights))
    for index, (col, item) in enumerate(zip(cols, highlights, strict=True)):
        with col.container(border=True, key=f"home_highlight_{index}"):
            st.caption(item.label)
            if item.event is not None:
                value = format_event_link(
                    item.event.get("Event Title", ""), item.event.get("Event URL", "")
                )
            else:
                value = html.escape(item.value)
            st.markdown(
                f'<div class="home-highlight-value">{value}</div>'
                f'<div class="home-highlight-detail">{html.escape(item.detail)}</div>',
                unsafe_allow_html=True,
            )
    nav_link("views/04_Insights.py", "See all insights")


def render_landing_page(df_up, df_past, member_count, speaker_aliases=None) -> None:
    overview = series_overview(df_up, df_past)
    named_series = [item for item in overview if item["series"].pattern is not None]

    st.markdown(
        """
        <section class="landing-hero">
            <div class="landing-eyebrow">Data Engineering Pilipinas</div>
            <h1 class="landing-title">Every DEP event, in one place</h1>
            <p class="landing-lead">
                DataMasters, AI Study Group, Open Track, learning sessions, kumustahan and
                community meetups. See what's coming, catch up on past sessions, offer to
                speak and rate the events you joined.
            </p>
        </section>
        """,
        unsafe_allow_html=True,
    )
    with st.container(key="landing_ctas", horizontal=True, gap="small"):
        nav_link("views/01_Events.py", "See all events")
        nav_link("views/02_Booking_Calendar.py", "Offer a talk")
        nav_link("views/03_Feedback.py", "Rate an event")
        nav_link("views/05_Sponsor.py", "Sponsor an event")

    next_event = None
    if df_up is not None and not df_up.empty:
        upcoming = df_up.assign(
            _when=pd.to_datetime(df_up["Date and Time"], errors="coerce", utc=True)
        ).dropna(subset=["_when"])
        if not upcoming.empty:
            next_event = upcoming.sort_values("_when").iloc[0]
    stats = [
        (f"{int(member_count):,}" if member_count else "n/a", "Meetup members"),
        (f"{0 if df_past is None else len(df_past):,}", "Events hosted"),
        (str(len(named_series)), "Event series"),
        (_event_date(next_event) if next_event is not None else "TBA", "Next event"),
    ]
    stat_cols = st.columns(len(stats))
    for col, (value, label) in zip(stat_cols, stats, strict=True):
        col.markdown(
            f'<div class="landing-stat"><div class="landing-stat-value">{html.escape(value)}'
            f'</div><div class="landing-stat-label">{label}</div></div>',
            unsafe_allow_html=True,
        )

    render_home_highlights(df_past, speaker_aliases)

    st.subheader("Why a hub?")
    st.markdown(
        "DEP runs many series at once, and each event is announced in its own Meetup post. "
        "That makes it hard to see what's coming, find past sessions from one series, offer "
        "to speak, or tell organizers how a session went. The hub brings those together:"
    )
    why_cols = st.columns(3)
    for col, (title, body) in zip(
        why_cols,
        (
            ("One schedule", "Upcoming and past events from every series, grouped by series."),
            ("A way to speak", "Open dates on a calendar, and a request form moderators review."),
            ("Feedback that sticks", "One rating per person per event, shown next to the event."),
        ),
        strict=True,
    ):
        with col.container(border=True):
            st.markdown(f"**{title}**")
            st.caption(body)

    st.subheader("Event series")
    if not overview:
        st.info("No events loaded yet.")
    for start in range(0, len(overview), 3):
        cols = st.columns(3)
        for col, item in zip(cols, overview[start : start + 3], strict=False):
            series = item["series"]
            with col.container(border=True, key=f"series_card_{series.slug}"):
                st.markdown(f"**{series.name}**")
                count = f"{item['total']} event{'s' if item['total'] != 1 else ''}"
                if item["upcoming"]:
                    count += f" · {item['upcoming']} upcoming"
                st.caption(f"{count}. {series.blurb}")
                highlight = item["next"] if item["next"] is not None else item["latest"]
                if highlight is not None:
                    prefix = "Next" if item["next"] is not None else "Latest"
                    title = str(highlight.get("Event Title", ""))
                    st.markdown(
                        f"{prefix}: {format_event_link(title, highlight.get('Event URL', ''))}"
                        f" · {_event_date(highlight)}",
                        unsafe_allow_html=True,
                    )
                nav_link(
                    "views/01_Events.py",
                    f"View {series.name} events",
                    query_params={"series": series.slug},
                )

    st.subheader("Explore the hub")
    explore_cols = st.columns(len(HUB_SECTIONS))
    for col, (path, label, body) in zip(explore_cols, HUB_SECTIONS, strict=True):
        with col.container(border=True):
            st.markdown(f"**{label}**")
            st.caption(body)
            nav_link(path, f"Open {label}")

    st.subheader("Up next")
    if next_event is None:
        st.info(
            "No upcoming events are posted yet. New events appear here as soon as they're "
            f"on [Meetup]({MEETUP_GROUP_URL})."
        )
    else:
        upcoming_rows = (
            with_series(df_up)
            .assign(_when=pd.to_datetime(df_up["Date and Time"], errors="coerce", utc=True))
            .dropna(subset=["_when"])
            .sort_values("_when")
            .head(3)
        )
        for _, row in upcoming_rows.iterrows():
            title = str(row.get("Event Title", ""))
            st.markdown(
                f"**{_event_date(row)}** · {format_event_link(title, row.get('Event URL', ''))}"
                f" · {row['Series']} · {format_event_mode(row.get('Online?'))}",
                unsafe_allow_html=True,
            )


# Chart colours per series: DEP blue and red first, then darker tones that keep
# at least 3:1 against white. Sun yellow is too light for marks (1.47:1).
SERIES_COLORS = {
    "DataMasters": "#0638a8",
    "AI Study Group": "#7a54a1",
    "Open Track": "#ce1427",
    "DEB Learning Sessions": "#047857",
    "Data Presenters Online": "#0e7490",
    "Kumustahan & Tambayan": "#b45309",
    "Community Meetups": "#be185d",
    "Talks & Workshops": "#5b6372",
}
SERIES_ORDER = [series.name for series in SERIES]
INSIGHT_WINDOWS = {"Last 6 months": 6, "Last 12 months": 12}
DEFAULT_INSIGHT_WINDOW = "Last 12 months"


def _style_chart(fig, template, height=320):
    fig.update_layout(
        template=template,
        height=height,
        margin=dict(l=8, r=8, t=8, b=8),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#1c2230"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, title=None),
    )
    return fig


def _takeaway(text: str) -> None:
    st.markdown(f'<p class="insight-takeaway">{html.escape(text)}</p>', unsafe_allow_html=True)


def _change_label(change) -> str | None:
    return None if change is None else f"{change * 100:+.0f}%"


def render_insights_page(
    df_past, feedback_df, speaker_aliases, plotly_template, member_history=None
) -> None:
    st.subheader("Insights")
    st.caption(
        "What DEP's events say about the community, each compared with the period before. "
        "Numbers are Meetup RSVPs (people who said they would go), not check-ins; "
        "medians keep a few very large events from skewing the picture."
    )
    choice = st.segmented_control(
        "Compare",
        options=list(INSIGHT_WINDOWS),
        default=DEFAULT_INSIGHT_WINDOW,
        key="insights_window",
    )
    window = insights.make_window(INSIGHT_WINDOWS[choice or DEFAULT_INSIGHT_WINDOW])
    before = f"vs the {window.months} months before"
    events = insights.prepare_events(df_past)
    if events.empty:
        st.info("No past events yet, so there is nothing to compare.")
        return

    # 1. Trend
    st.markdown('<div id="trend"></div>', unsafe_allow_html=True)
    st.subheader("How are we trending?")
    periods = insights.compare_periods(events, window)
    _takeaway(insights.trend_takeaway(periods, window))
    recent, prior = periods["recent"], periods["prior"]
    median_change = insights.pct_change(recent["median_attendance"], prior["median_attendance"])
    tiles = st.columns(4)
    tiles[0].metric(
        "Events", recent["events"], delta=recent["events"] - prior["events"], help=before
    )
    tiles[1].metric(
        "Median RSVPs",
        insights._fmt(recent["median_attendance"]),
        delta=_change_label(median_change),
        help=before,
    )
    tiles[2].metric(
        "Total RSVPs",
        f"{recent['total_attendance']:,}",
        delta=f"{recent['total_attendance'] - prior['total_attendance']:+,}",
        help=before,
    )
    tiles[3].metric(
        "Active series",
        recent["active_series"],
        delta=recent["active_series"] - prior["active_series"],
        help=before,
    )
    monthly = insights.monthly_activity(events, window)
    medians = insights.monthly_median_attendance(events, window)
    boundary = window.recent_start.tz_localize(None)
    left, right = st.columns(2)
    with left:
        st.markdown("**Events per month, by series**")
        fig = px.bar(
            monthly,
            x="month",
            y="events",
            color="series",
            color_discrete_map=SERIES_COLORS,
            category_orders={"series": SERIES_ORDER},
            labels={"month": "", "events": "Events", "series": "Series"},
        )
        fig.add_vline(x=boundary, line_dash="dot", line_color="#5b6372")
        st.plotly_chart(_style_chart(fig, plotly_template), width="stretch")
    with right:
        st.markdown("**Median RSVPs per month**")
        fig = px.line(
            medians,
            x="month",
            y="median_attendance",
            markers=True,
            labels={"month": "", "median_attendance": "Median RSVPs"},
            hover_data={"events": True},
        )
        fig.update_traces(line=dict(color="#0638a8", width=3))
        fig.add_vline(x=boundary, line_dash="dot", line_color="#5b6372")
        st.plotly_chart(_style_chart(fig, plotly_template), width="stretch")
    st.caption(f"The dotted line marks where the {window.label()} begin.")
    render_member_growth(member_history, plotly_template)

    # 2. Series
    st.markdown('<div id="series"></div>', unsafe_allow_html=True)
    st.subheader("Which series are growing or fading?")
    scorecard = insights.series_scorecard(events, window)
    _takeaway(insights.series_takeaway(scorecard))
    if not scorecard.empty:
        table = scorecard.assign(
            **{
                "Last held": scorecard["Last held"].dt.strftime("%b %d, %Y"),
                # Text with "—" for no data; st.dataframe shows missing numbers as "None".
                "Median RSVPs (recent)": scorecard["Median RSVPs (recent)"].map(
                    lambda v: "—" if pd.isna(v) else insights._fmt(v)
                ),
                "Median RSVPs (before)": scorecard["Median RSVPs (before)"].map(
                    lambda v: "—" if pd.isna(v) else insights._fmt(v)
                ),
                "Change": scorecard["Change"].map(
                    lambda v: "—" if pd.isna(v) else f"{v * 100:+.0f}%"
                ),
                "Events": "/Meetup_Events?series=" + scorecard["slug"],
            }
        ).drop(columns="slug")
        st.dataframe(
            table,
            hide_index=True,
            width="stretch",
            column_config={
                "Events (recent)": st.column_config.NumberColumn(f"Events ({window.label()})"),
                "Events (before)": st.column_config.NumberColumn("Events (before)"),
                "Median RSVPs (recent)": st.column_config.TextColumn("Median RSVPs"),
                "Median RSVPs (before)": st.column_config.TextColumn("Median (before)"),
                "Change": st.column_config.TextColumn("Change"),
                "Events": st.column_config.LinkColumn("Events", display_text="View events"),
            },
        )
        st.caption(
            f"Growing or slowing means median RSVPs moved by more than "
            f"{insights.CHANGE_THRESHOLD:.0%} with at least {insights.MIN_EVENTS_TO_COMPARE} "
            f"events in each period. Dormant means no event in "
            f"{insights.DORMANT_AFTER_DAYS // 30} months."
        )
        timeline = events[events["when"] > window.prior_start].copy()
        if not timeline.empty:
            timeline["when"] = timeline["when"].dt.tz_localize(None)
            timeline["attendance"] = timeline["attendance"].fillna(0)
            st.markdown("**Every event, by series** (dot size is RSVPs)")
            fig = px.scatter(
                timeline,
                x="when",
                y="series",
                size="attendance",
                size_max=28,
                color="series",
                color_discrete_map=SERIES_COLORS,
                category_orders={"series": SERIES_ORDER},
                hover_name="Event Title",
                labels={"when": "", "series": "", "attendance": "RSVPs"},
            )
            fig.add_vline(x=boundary, line_dash="dot", line_color="#5b6372")
            fig.update_layout(showlegend=False)
            height = 80 + 44 * timeline["series"].nunique()
            st.plotly_chart(_style_chart(fig, plotly_template, height=height), width="stretch")

    # 3. Crowd
    st.markdown('<div id="crowd"></div>', unsafe_allow_html=True)
    st.subheader("What draws a crowd?")
    _takeaway(insights.crowd_takeaway(events, window))
    left, right = st.columns([3, 2])
    with left:
        st.markdown(f"**Most RSVPs, {window.label()}**")
        top = insights.top_events(events, window)
        if top.empty:
            st.info(f"No RSVP figures for the {window.label()}.")
        else:
            render_responsive_table(
                pd.DataFrame(
                    {
                        "Event": [
                            format_event_link(t, u)
                            for t, u in zip(top["Event Title"], top["Event URL"], strict=True)
                        ],
                        "Series": top["series"],
                        "Date": top["when"].dt.strftime("%b %d, %Y"),
                        "RSVPs": top["attendance"].astype(int),
                    }
                ),
                allow_html_columns=["Event"],
            )
    with right:
        st.markdown("**RSVPs by weekday, against each series' norm**")
        by_weekday, weekday_period = insights.weekday_events(events, window)
        if by_weekday.empty:
            st.info("Not enough events per weekday yet.")
        else:
            fig = px.bar(
                by_weekday,
                x="relative",
                y="weekday",
                orientation="h",
                text=by_weekday["events"].map(lambda n: f"{n} events"),
                labels={"relative": "× series median", "weekday": ""},
            )
            fig.update_traces(
                marker_color="#0638a8", textposition="inside", insidetextanchor="start"
            )
            fig.update_traces(textfont=dict(color="#ffffff"))
            fig.add_vline(x=1, line_dash="dot", line_color="#ce1427")
            fig.update_xaxes(range=[0, max(1.5, float(by_weekday["relative"].max()) * 1.1)])
            fig.update_yaxes(autorange="reversed")
            st.plotly_chart(_style_chart(fig, plotly_template, height=300), width="stretch")
        st.caption(
            insights.weekday_takeaway(by_weekday)
            + f" The dotted line is each series' usual crowd. Covers {weekday_period};"
            f" weekdays with fewer than {insights.MIN_EVENTS_PER_WEEKDAY} events are left out."
        )

    # 4. Speakers
    st.markdown('<div id="speakers"></div>', unsafe_allow_html=True)
    st.subheader("Who's speaking?")
    appearances = speaker_appearances(df_past, speaker_aliases)
    pipeline = insights.speaker_pipeline(appearances)
    _takeaway(insights.speaker_takeaway(pipeline, appearances))
    with_speaker, total = insights.speaker_coverage(df_past)
    if total and with_speaker < total:
        st.caption(
            f"{total - with_speaker} of {total} past events have no speaker listed on Meetup, "
            f"so these figures cover {with_speaker} events. Adding speakers to the Meetup "
            "posts fills them in."
        )
    left, right = st.columns(2)
    with left:
        st.markdown("**New and returning speakers per year**")
        if pipeline.empty:
            st.info("No speakers listed yet.")
        else:
            long = pipeline.melt(id_vars="year", var_name="kind", value_name="speakers")
            long["kind"] = long["kind"].map({"first_time": "First time", "returning": "Returning"})
            fig = px.bar(
                long,
                x="year",
                y="speakers",
                color="kind",
                color_discrete_map={"First time": "#0638a8", "Returning": "#ce1427"},
                labels={"year": "", "speakers": "Speakers", "kind": ""},
            )
            fig.update_xaxes(type="category")
            st.plotly_chart(_style_chart(fig, plotly_template, height=300), width="stretch")
    with right:
        st.markdown(f"**Past speakers to invite back** (none in the {window.label()})")
        invite = insights.invite_back(appearances, window)
        if invite.empty:
            st.info("Every past speaker has spoken recently.")
        else:
            render_responsive_table(invite)

    # 5. Feedback
    st.markdown('<div id="ratings"></div>', unsafe_allow_html=True)
    st.subheader("What do attendees think?")
    ratings = insights.ratings_by_series(events, feedback_df)
    if ratings.empty:
        st.info("No ratings yet. They appear here once attendees rate events on the Feedback page.")
    else:
        rated, held = int(ratings["Events rated"].sum()), len(events)
        _takeaway(f"{rated} of {held} past events have at least one rating.")
        render_responsive_table(ratings)


MEMBER_BAR_LABEL_LIMIT = 13


def render_member_growth(member_history, plotly_template) -> None:
    st.markdown("**Meetup members by month**")
    monthly = insights.monthly_members(member_history)
    if monthly.empty:
        st.caption(
            "Member counts are saved with each daily data refresh; "
            "monthly growth appears here once two months are recorded."
        )
        return
    st.caption(insights.member_growth_takeaway(member_history))
    growth = monthly.dropna(subset=["change"])
    if growth.empty:
        return
    growth = growth.assign(
        label=growth["month"].dt.strftime("%b %Y"),
        direction=[
            "Estimated" if estimated else ("Lost" if change < 0 else "Gained")
            for change, estimated in zip(growth["change"], growth["estimated"], strict=True)
        ],
        change=growth["change"].astype(int),
        kind=growth["estimated"].map({True: "estimated", False: "recorded"}),
    )
    # Value labels stay readable for about a year of bars; beyond that, hover.
    show_values = len(growth) <= MEMBER_BAR_LABEL_LIMIT
    fig = px.bar(
        growth,
        x="label",
        y="change",
        text="change" if show_values else None,
        color="direction",
        color_discrete_map={"Gained": "#0638a8", "Lost": "#ce1427", "Estimated": "#9db4e3"},
        custom_data=["member_count", "kind"],
        labels={"label": "", "change": "Members gained"},
    )
    fig.update_traces(
        texttemplate="%{text:+,}" if show_values else None,
        textposition="outside" if show_values else "none",
        cliponaxis=False,
        hovertemplate=(
            "%{x}: %{y:+,} members (%{customdata[1]})"
            "<br>%{customdata[0]:,} in total<extra></extra>"
        ),
    )
    fig.update_layout(showlegend=False, xaxis_type="category")
    st.plotly_chart(_style_chart(fig, plotly_template, height=260), width="stretch")
    if growth["estimated"].any():
        st.caption(
            "Light bars are estimated from when current members joined, so members "
            "who later left are not counted. Dark bars are recorded counts."
        )


def render_speaker_directory(df_past, speaker_aliases) -> None:
    st.markdown('<div id="speaker-directory"></div>', unsafe_allow_html=True)
    st.subheader("Speaker directory")
    # Latest talk first, so people who spoke years ago don't fill the top of the list.
    speaker_board = build_speaker_leaderboard(df_past, speaker_aliases, latest_first=True)
    if speaker_board.empty:
        st.info("No speaker data available yet.")
        return
    choice = st.session_state.get("insights_window") or DEFAULT_INSIGHT_WINDOW
    window = insights.make_window(
        INSIGHT_WINDOWS.get(choice, INSIGHT_WINDOWS[DEFAULT_INSIGHT_WINDOW])
    )
    recent = insights.recent_speakers(speaker_appearances(df_past, speaker_aliases), window)
    st.markdown(f"**Top speakers, {window.label()}**")
    st.caption("Ranked by talks in this period, then by average RSVPs.")
    if recent.empty:
        st.info(f"No speakers are listed on events in the {window.label()}.")
    else:
        leader_cols = st.columns(3)
        for idx, row in enumerate(recent.head(3).to_dict(orient="records")):
            talks = int(row["Talks"])
            with leader_cols[idx]:
                st.markdown(
                    f"""
                    <div class="leader-card">
                        <div class="leader-rank">#{idx + 1}</div>
                        <div class="leader-name">{html.escape(clean_title(row["Speaker"]))}</div>
                        <div class="leader-count">{talks} talk{"s" if talks != 1 else ""} | avg RSVPs {int(row["Avg RSVPs"])} | last {html.escape(row["Last talk"])}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
    st.caption("Every speaker, latest talk first.")
    selected_speaker = st.selectbox(
        "Select a speaker",
        options=speaker_board["Speaker"].tolist(),
        key="speaker_event_selector",
    )
    selected_events = speaker_events(df_past, selected_speaker, speaker_aliases)
    st.markdown(f"**Events facilitated by {sanitize_title(selected_speaker)}**")
    if selected_events.empty:
        st.info("No events found for this speaker.")
        return
    display = selected_events.copy()
    display["Date and Time"] = pd.to_datetime(
        display["Date and Time"], errors="coerce"
    ).dt.strftime("%a, %b %d, %Y %I:%M %p")
    display["Event Title"] = display.apply(
        lambda row: format_event_link(row["Event Title"], row["Event URL"]), axis=1
    )
    if "Online?" in display.columns:
        display["Online?"] = display["Online?"].apply(format_yes_no)
    display = display.drop(columns=["Event URL", "Event ID", "Speakers Raw"], errors="ignore")
    render_responsive_table(display, allow_html_columns=["Event Title"])


SITE_TITLE = "DEP Events Hub"
SITE_SUBTITLE = "Meetups, speaker bookings, feedback and community insights"


def render_header(logo: str) -> None:
    # The title is the link home. It is a page link rather than an <a href="/">,
    # which would reload the app and drop session state such as a password sign-in.
    nav_enabled = bool(st.session_state.get(NAV_ENABLED_KEY))
    with st.container(key="dep_header", horizontal=True, vertical_alignment="center", gap="medium"):
        with st.container(
            key="dep_brand",
            horizontal=True,
            vertical_alignment="center",
            gap="small",
            width="content",
        ):
            if logo:
                # The logo links to the DEP website; the title next to it links home.
                st.markdown(
                    f'<a {DEP_WEBSITE_LINK_ATTRS} class="header-logo-link">'
                    f'<img src="data:image/png;base64,{logo}" class="header-logo" '
                    'alt="Data Engineering Pilipinas website (opens in a new tab)"></a>',
                    unsafe_allow_html=True,
                    width="content",
                )
            with st.container(key="dep_brand_text", gap=None, width="content"):
                if nav_enabled:
                    st.page_link(HOME.path, label=SITE_TITLE)
                else:
                    st.markdown(
                        f'<div class="header-title">{SITE_TITLE}</div>', unsafe_allow_html=True
                    )
                st.markdown(
                    f'<div class="header-subtitle">{SITE_SUBTITLE}</div>', unsafe_allow_html=True
                )
        render_header_nav()


def main():
    st.set_page_config(page_title="DEP Events Hub", layout="wide")

    if __name__ == "__main__" or "DEP_PAGE" not in st.session_state:
        st.session_state["DEP_PAGE"] = "all"
        os.environ["DEP_PAGE"] = "all"

    # Sign-in lands on the home page; send the visitor back where they started.
    if st.session_state.get("DEP_PAGE") == "home":
        return_to = sign_in_return_page()
        if return_to:
            page, query_params = return_to
            st.session_state[_SIGN_IN_RETURNED_KEY] = True
            st.switch_page(page, query_params=query_params)
    else:
        forget_sign_in_page()

    is_narrow = is_mobile_client(_request_headers())
    plotly_template = "plotly_white"

    PAGE_VIEW = (
        (
            st.session_state.get("DEP_PAGE")
            if "DEP_PAGE" in st.session_state
            else os.getenv("DEP_PAGE", "all")
        )
        .strip()
        .lower()
    )

    dashboard = load_dashboard_data(URLNAME)
    df_up = dashboard["df_up"]
    df_past = dashboard["df_past"]
    speaker_aliases = {
        **load_seed_speaker_aliases(),
        **load_speaker_aliases(SPEAKER_OVERRIDES_PATH),
    }
    member_count = dashboard["member_count"]
    pulse_source = dashboard["source"]
    pulse_saved_at = dashboard["saved_at"]
    feedback_df = load_feedback(FEEDBACK_DATA_PATH)
    logger.info("Dashboard data loaded. source=%s members=%s", pulse_source, member_count)

    st.markdown(
        """
        <style>
            :root {
                /* DEP logo colours. Yellow is for accents only: 1.47:1 on white. */
                --dep-blue: #0638a8;
                --dep-blue-deep: #04287a;
                --dep-red: #ce1427;
                --dep-yellow: #fcd116;
                --dep-ink: #0f0f0f;
                --dep-bg-start: #eef3fc;
                --dep-bg-mid: #f5f7fc;
                --dep-bg-end: #f5f7fc;
                --dep-surface: #ffffff;
                --dep-surface-muted: #f5f7fc;
                --dep-surface-soft: #eef3fc;
                --dep-border: #d6deee;
                --dep-border-soft: #eef3fc;
                --dep-text: #1c2230;
                --dep-text-muted: #3f4654;
                --dep-text-soft: #3f4654;
                --dep-text-subtle: #5b6372;
                --dep-accent: var(--dep-blue);
                --dep-accent-soft: #e6edfa;
                --dep-success: #047857;
                --dep-success-soft: #ecf8f3;
                --dep-success-border: #065f46;
                --dep-gradient-start: var(--dep-blue-deep);
                --dep-gradient-mid: var(--dep-blue);
                --dep-gradient-end: var(--dep-blue);
                --dep-shadow: rgba(6, 56, 168, 0.08);
                --dep-shadow-strong: rgba(4, 40, 122, 0.22);
                --dep-flag-stripe: linear-gradient(
                    90deg,
                    var(--dep-blue) 0 40%,
                    var(--dep-red) 40% 70%,
                    var(--dep-yellow) 70% 100%
                );
            }
            .stApp {
                background: radial-gradient(
                    circle at 15% 0%,
                    var(--dep-bg-start) 0%,
                    var(--dep-bg-mid) 45%,
                    var(--dep-bg-end) 100%
                );
                color: var(--dep-text);
            }
            html {
                color-scheme: light;
                scroll-padding-top: 140px;
            }
            /* Streamlit's own top bar is replaced by the DEP header below. */
            header[data-testid="stHeader"] {
                display: none;
            }
            div[data-testid="stMainBlockContainer"] {
                padding-top: 0;
            }
            /* Streamlit wraps the header in a box of its own height, so the wrapper
               is what sticks to the top of the scrolling page. */
            div[data-testid="stLayoutWrapper"]:has(> .st-key-dep_header) {
                position: sticky;
                top: 0;
                z-index: 1000;
            }
            .st-key-dep_header {
                position: relative;
                width: calc(100% + 2rem) !important;
                max-width: none !important;
                flex-wrap: wrap;
                row-gap: 4px;
                background: var(--dep-surface);
                border-bottom: 1px solid var(--dep-border);
                box-shadow: 0 6px 12px var(--dep-shadow);
                margin: 0 -1rem 12px -1rem;
                padding: 8px 1rem 10px 1rem;
            }
            .st-key-dep_header::after {
                content: "";
                position: absolute;
                left: 0;
                right: 0;
                bottom: -1px;
                height: 4px;
                background: var(--dep-flag-stripe);
            }
            .st-key-dep_nav {
                flex-wrap: wrap;
            }
            /* The title link home: styled as the site name, not as a menu item. */
            .st-key-dep_brand_text a {
                padding: 0 !important;
                background: transparent !important;
            }
            .st-key-dep_brand_text a p,
            .st-key-dep_brand_text a span {
                font-size: 1.4rem !important;
                font-weight: 800 !important;
                color: var(--dep-ink) !important;
                line-height: 1.2;
            }
            .st-key-dep_brand_text a:hover p,
            .st-key-dep_brand_text a:hover span {
                color: var(--dep-blue) !important;
            }
            .st-key-dep_nav a,
            .st-key-dep_nav button {
                font-weight: 600;
            }
            .header-left {
                display: flex;
                align-items: center;
                gap: 12px;
            }
            /* Streamlit pulls markdown up by 1rem, which would overlap the menu. */
            .st-key-dep_header div[data-testid="stMarkdownContainer"] {
                margin-bottom: 0 !important;
            }
            .header-logo {
                height: 3.5rem;
                width: auto;
                max-height: none;
                display: block;
                margin: 0;
                border-radius: 10px;
                background: var(--dep-surface);
            }
            .header-title-wrap {
                display: flex;
                flex-direction: column;
                text-align: left;
                margin-left: 6px;
            }
            .header-title {
                font-size: 1.4rem;
                font-weight: 800;
                color: var(--dep-ink);
                letter-spacing: 0.2px;
                margin: 0;
                line-height: 1.1;
            }
            .header-subtitle {
                color: var(--dep-text-muted);
                margin-top: 2px;
                font-size: 0.8rem;
                margin: 0;
            }
            .insight-takeaway {
                font-size: 1.05rem;
                font-weight: 600;
                color: var(--dep-ink);
                border-left: 4px solid var(--dep-yellow);
                padding: 2px 0 2px 12px;
                margin: 0 0 12px 0;
            }
            .landing-hero {
                margin: 8px 0 4px 0;
                padding: 28px 28px 20px 28px;
                border-radius: 16px;
                background: linear-gradient(120deg, var(--dep-blue-deep) 0%, var(--dep-blue) 100%);
                border-top: 4px solid var(--dep-yellow);
                color: #ffffff;
            }
            .landing-eyebrow {
                font-size: 0.8rem;
                font-weight: 700;
                letter-spacing: 1.2px;
                text-transform: uppercase;
                color: var(--dep-yellow);
            }
            .landing-title {
                color: #ffffff !important;
                font-size: 2.2rem !important;
                font-weight: 800 !important;
                margin: 6px 0 8px 0 !important;
                padding: 0 !important;
            }
            .landing-lead {
                max-width: 760px;
                font-size: 1.05rem;
                line-height: 1.55;
                color: #ffffff;
                margin: 0;
            }
            .st-key-landing_ctas {
                margin: 4px 0 12px 0;
            }
            .st-key-landing_ctas a {
                border: 1px solid var(--dep-blue);
                border-radius: 999px;
                padding: 4px 14px !important;
            }
            .landing-stat {
                background: var(--dep-surface);
                border: 1px solid var(--dep-border);
                border-radius: 12px;
                padding: 12px 14px;
                text-align: center;
            }
            .landing-stat-value {
                font-size: 1.5rem;
                font-weight: 800;
                color: var(--dep-blue);
            }
            /* Same-height highlight cards in a row (columns stack on phones). */
            [data-testid="stColumn"]:has([class*="st-key-home_highlight_"])
                > [data-testid="stVerticalBlock"] {
                height: 100%;
            }
            [data-testid="stLayoutWrapper"]:has(> [class*="st-key-home_highlight_"]) {
                flex-grow: 1;
            }
            [class*="st-key-home_highlight_"] {
                align-self: stretch;
            }
            .home-highlight-value {
                font-size: 1.15rem;
                font-weight: 800;
                color: var(--dep-blue);
                line-height: 1.3;
                overflow-wrap: anywhere;
            }
            .home-highlight-value a {
                color: var(--dep-blue);
            }
            .home-highlight-detail {
                font-size: 0.85rem;
                color: var(--dep-text-subtle);
                margin-top: 4px;
            }
            .landing-stat-label {
                font-size: 0.85rem;
                color: var(--dep-text-subtle);
            }
            .leader-card {
                background: var(--dep-surface);
                border: 1px solid var(--dep-border);
                border-radius: 12px;
                padding: 12px 14px;
                box-shadow: 0 8px 18px var(--dep-shadow);
                margin-bottom: 10px;
            }
            .leader-rank {
                font-size: 0.8rem;
                color: var(--dep-text-subtle);
                text-transform: uppercase;
                margin-bottom: 4px;
            }
            .leader-name {
                font-size: 1.03rem;
                color: var(--dep-text);
                font-weight: 700;
                margin-bottom: 3px;
            }
            .leader-count {
                font-size: 0.9rem;
                color: var(--dep-text-soft);
            }
            .table-wrap {
                width: 100%;
                overflow-x: auto;
                border: 1px solid var(--dep-border);
                border-radius: 10px;
                background: var(--dep-surface);
            }
            .dep-table {
                width: 100%;
                border-collapse: collapse;
                table-layout: auto;
                font-size: 0.93rem;
                color: var(--dep-text);
            }
            .dep-table th {
                background: var(--dep-surface-muted);
                color: var(--dep-text);
                text-align: left;
                padding: 10px 12px;
                border-bottom: 1px solid var(--dep-border);
                white-space: nowrap;
            }
            .dep-table td {
                padding: 10px 12px;
                border-bottom: 1px solid var(--dep-border-soft);
                vertical-align: top;
                white-space: normal;
                overflow-wrap: break-word;
            }
            .dep-table tr:last-child td {
                border-bottom: none;
            }
            h2, .stSubheader {
                font-size: 1.25rem;
                margin-top: 0.6rem;
            }
            .footer-text {
                color: var(--dep-text-soft);
                font-size: 0.9rem;
                margin: 32px auto 12px auto;
                max-width: 1100px;
                text-align: center;
                opacity: 0.85;
            }
            .footer-text a {
                color: var(--dep-blue);
                text-decoration: underline;
                text-underline-offset: 2px;
            }
            .header-logo-link {
                display: inline-flex;
                border-radius: 6px;
            }
            /* Streamlit sets "a:focus { outline: none }" on Markdown links, so
               these selectors are made more specific to keep a keyboard focus ring. */
            .st-key-dep_brand a.header-logo-link:focus-visible,
            .stMarkdown .footer-text a:focus-visible {
                outline: 2px solid var(--dep-blue);
                outline-offset: 2px;
            }
            @media (max-width: 768px) {
                .header-title,
                .st-key-dep_brand_text a p,
                .st-key-dep_brand_text a span {
                    font-size: 1.2rem !important;
                }
                .header-subtitle {
                    display: none;
                }
                /* On phones the menu takes its own row under the title. */
                .st-key-dep_header {
                    flex-wrap: wrap !important;
                }
                .st-key-dep_header > div:has(> .st-key-dep_nav) {
                    flex: 1 1 100% !important;
                    width: 100% !important;
                }
                .st-key-dep_nav {
                    justify-content: flex-start;
                    width: 100% !important;
                }
                .header-logo {
                    height: 2.8rem;
                }
                /* Safari on iPhone zooms the page in when a field smaller than
                   16px gets focus, and Streamlit's fields are 14px. */
                input,
                textarea,
                [contenteditable="true"] {
                    font-size: 16px !important;
                }
                .dep-table {
                    font-size: 0.85rem;
                }
                .dep-table th, .dep-table td {
                    padding: 8px 9px;
                }
            }
        </style>
        """,
        unsafe_allow_html=True,
    )
    render_header(logo)

    if pulse_source == "Unavailable":
        st.error(
            "Event data can't be loaded right now, so this page may look empty. "
            "Please try again later."
        )
    elif pulse_source not in ("Live API", SAVED_SOURCE):
        st.warning(
            "Meetup can't be reached right now, so this page shows saved data. "
            "Some numbers may be out of date."
        )
    if PAGE_VIEW == "home":
        render_landing_page(df_up, df_past, member_count, speaker_aliases)
    # Only the Events tables change in compact view, so the toggle lives there
    # and other pages (the calendar above all) start with their content.
    compact_view = is_narrow
    if PAGE_VIEW == "events":
        compact_view = st.toggle(
            "Compact mobile view",
            value=is_narrow,
            help="Use shorter tables and tighter text for small screens.",
            key="compact_view",
        )

    def render_meetup_events_section(feedback_df=None):
        st.markdown('<div id="events"></div>', unsafe_allow_html=True)
        st.subheader("DEP Events")
        st.caption(
            "Every Data Engineering Pilipinas event, from DataMasters and AI Study Group "
            "to Open Track and community meetups. Pick a series to see only its events."
        )

        series_options = [ALL_SERIES] + [series.name for series in SERIES]
        requested_series = BY_SLUG.get((_query_param_value("series") or "").lower())
        series_value = st.selectbox(
            "Series",
            options=series_options,
            index=series_options.index(requested_series.name) if requested_series else 0,
            key="events_series",
        )
        df_up_events = filter_events_by_series(df_up, series_value)
        df_past_events = filter_events_by_series(df_past, series_value)

        feedback_by_event = {}
        feedback_counts = {}
        if feedback_df is not None and not feedback_df.empty:
            fb = feedback_df.copy()
            fb["rating"] = pd.to_numeric(fb["rating"], errors="coerce")
            fb = fb.dropna(subset=["rating"])
            feedback_by_event = (
                fb.groupby("event_id", observed=True)["rating"].mean().round(1).to_dict()
            )
            feedback_counts = fb.groupby("event_id", observed=True).size().to_dict()

        # With nothing coming up (overall or in the chosen series), open on the past
        # events instead of an empty tab.
        tab1, tab2 = st.tabs(
            [UPCOMING_TAB, PAST_TAB],
            default=PAST_TAB if df_up_events.empty else UPCOMING_TAB,
        )

        # The year/month filter browses the archive only. Applying it to
        # upcoming events hid every event scheduled in a later year.
        with tab1:
            if not df_up_events.empty:
                df_up_display = with_series(df_up_events)
                date_fmt = "%a, %b %d, %Y" if compact_view else "%a, %b %d, %Y %I:%M %p"
                df_up_display["Date and Time"] = pd.to_datetime(
                    df_up_display["Date and Time"]
                ).dt.strftime(date_fmt)
                df_up_display["Event Title"] = df_up_display.apply(
                    lambda row: format_event_link(row["Event Title"], row["Event URL"]),
                    axis=1,
                )

                def _event_feedback_cell(row):
                    event_id = str(row.get("Event ID", "")).strip()
                    link = format_feedback_link(event_id, row.get("Event Title", ""))
                    if event_id in feedback_by_event:
                        avg_rating = feedback_by_event[event_id]
                        count = feedback_counts.get(event_id, 0)
                        count_label = f" ({count})" if count > 1 else ""
                        return f"{link} ⭐ {avg_rating:.1f}{count_label}"
                    return link

                df_up_display["Feedback"] = df_up_display.apply(_event_feedback_cell, axis=1)
                if compact_view:
                    df_up_display = compact_columns(
                        df_up_display, ["Event Title", "Date and Time", "Feedback"]
                    )
                else:
                    df_up_display.insert(1, "Series", df_up_display.pop("Series"))
                    df_up_display = df_up_display.drop(
                        columns=["Event URL", "Event ID", "Speakers Raw"], errors="ignore"
                    )
                render_responsive_table(
                    df_up_display, allow_html_columns=["Event Title", "Feedback"]
                )
            else:
                st.info(
                    "No upcoming events are posted yet. See the Past Events tab, or check "
                    f"[Meetup]({MEETUP_GROUP_URL}) for new ones."
                )

        with tab2:
            available_years = event_years(df_past_events)
            year_options: list[Any] = [ALL_YEARS, *available_years]
            # The archive opens on the latest year; a single series is short
            # enough to show whole.
            if series_value == ALL_SERIES and available_years:
                default_year: Any = available_years[-1]
            else:
                default_year = ALL_YEARS
            year_col, month_col, reset_col = st.columns(3)
            year_value = year_col.selectbox(
                "Filter year",
                options=year_options,
                index=year_options.index(default_year),
                key=f"events_year_{series_value}",
            )
            month_value = month_col.selectbox("Filter month", options=MONTH_FILTER_OPTIONS, index=0)
            if reset_col.button("Clear filters"):
                year_value = default_year
                month_value = MONTH_FILTER_OPTIONS[0]
            df_past_filtered = filter_events_by_period(df_past_events, year_value, month_value)
            if not df_past_filtered.empty:
                df_past_display = with_series(df_past_filtered)
                df_past_display["Date and Time"] = pd.to_datetime(df_past_display["Date and Time"])
                df_past_display = df_past_display.sort_values(
                    "Date and Time", ascending=False
                ).reset_index(drop=True)
                date_fmt = "%a, %b %d, %Y" if compact_view else "%a, %b %d, %Y %I:%M %p"
                df_past_display["Date and Time"] = df_past_display["Date and Time"].dt.strftime(
                    date_fmt
                )
                df_past_display["Event Title"] = df_past_display.apply(
                    lambda row: format_event_link(row["Event Title"], row["Event URL"]),
                    axis=1,
                )

                def _event_feedback_cell(row):
                    event_id = str(row.get("Event ID", "")).strip()
                    link = format_feedback_link(event_id, row.get("Event Title", ""))
                    if event_id in feedback_by_event:
                        avg_rating = feedback_by_event[event_id]
                        count = feedback_counts.get(event_id, 0)
                        count_label = f" ({count})" if count > 1 else ""
                        return f"{link} ⭐ {avg_rating:.1f}{count_label}"
                    return link

                df_past_display["Feedback"] = df_past_display.apply(_event_feedback_cell, axis=1)
                if compact_view:
                    df_past_display = compact_columns(
                        df_past_display,
                        ["Event Title", "Date and Time", "No. of Attendees", "Feedback"],
                    )
                else:
                    df_past_display.insert(1, "Series", df_past_display.pop("Series"))
                    df_past_display = df_past_display.drop(
                        columns=["Event URL", "Event ID", "Speakers Raw"], errors="ignore"
                    )
                render_responsive_table(
                    df_past_display, allow_html_columns=["Event Title", "Feedback"]
                )
            else:
                st.info("No past events found.")

        render_feedback_submission(feedback_df, df_up, df_past)

    def render_feedback_page(feedback_df=None):
        st.markdown('<div id="feedback"></div>', unsafe_allow_html=True)
        st.subheader("Community Feedback")
        if feedback_df is None or feedback_df.empty:
            st.info("No feedback has been submitted yet.")
            return

        fb = feedback_df.copy()
        fb["rating"] = pd.to_numeric(fb["rating"], errors="coerce")
        fb["submitted_at"] = pd.to_datetime(fb["submitted_at"], errors="coerce")
        fb = fb.sort_values("submitted_at", ascending=False)

        average_rating = fb["rating"].mean()
        total_feedback = len(fb)
        unique_events = fb["event_id"].nunique()

        st.markdown(
            f"<div style='margin-bottom:10px;'>"
            f"<strong>{total_feedback}</strong> feedback entries received across "
            f"<strong>{unique_events}</strong> events — average score <strong>{average_rating:.1f}</strong>."
            f"</div>",
            unsafe_allow_html=True,
        )

        display_df = fb["event_id event_title rating comment submitted_at".split()].copy()
        display_df["submitted_at"] = (
            display_df["submitted_at"].dt.strftime("%Y-%m-%d %H:%M UTC").fillna("")
        )
        render_responsive_table(display_df)

    # --- Meetup Events ---
    if PAGE_VIEW == "events":
        render_meetup_events_section(feedback_df=feedback_df)

    if PAGE_VIEW == "feedback":
        render_feedback_page(feedback_df=feedback_df)
        render_feedback_submission(feedback_df, df_up, df_past)

    if PAGE_VIEW == "calendar":
        render_community_calendar_section(feedback_df, df_up, df_past, narrow_viewport=is_narrow)

    if PAGE_VIEW == "sponsor":
        render_sponsor_page(df_up)

    if PAGE_VIEW == "admin":
        render_moderator_access()
        if not is_moderator_authenticated():
            st.caption("Sign in as a moderator to manage booking and sponsor requests.")
        else:
            bookings_df = load_event_bookings(EVENT_BOOKINGS_PATH)
            render_admin_booking_page(bookings_df)
            render_admin_sponsor_requests()

    if PAGE_VIEW == "insights":
        render_insights_page(
            df_past,
            feedback_df,
            speaker_aliases,
            plotly_template,
            member_history=member_estimates.with_estimates(
                load_member_history(SNAPSHOT_PATH), member_estimates.load_estimates()
            ),
        )
        render_speaker_directory(df_past, speaker_aliases)

    st.caption(f"Data source: {pulse_source} | Last refresh: {pulse_saved_at or 'n/a'}")
    st.markdown(
        '<div class="footer-text">Copyright © 2026 Katherine Bulac for '
        f"<a {DEP_WEBSITE_LINK_ATTRS}>Data Engineering Pilipinas</a> Community.</div>",
        unsafe_allow_html=True,
    )


if __name__ == "__main__":
    main()
