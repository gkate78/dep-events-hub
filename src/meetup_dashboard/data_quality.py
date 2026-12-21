"""Checks on freshly fetched Meetup data before it replaces the saved snapshot.

The snapshot is the fallback when Meetup is down, so a bad fetch (a truncated
page, a schema change, an empty response) must not overwrite a good one.

Errors block the save and fail the daily refresh. Warnings are logged and the
data is saved anyway. Pure pandas, no Streamlit.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

ERROR = "error"
WARNING = "warning"

REQUIRED_COLUMNS = ("Event ID", "Event Title", "Date and Time", "Event URL")
# Past events are only removed when an organiser deletes one, so losing more
# than this share since the last snapshot means the fetch came back incomplete.
MAX_PAST_EVENT_LOSS = 0.05
# Membership rarely falls by more than a few people a day.
MAX_MEMBER_DROP = 0.05


@dataclass(frozen=True)
class Issue:
    level: str
    message: str


def _frame_issues(df: pd.DataFrame, name: str) -> list[Issue]:
    issues: list[Issue] = []
    missing = [column for column in REQUIRED_COLUMNS if column not in df.columns]
    if missing:
        return [Issue(ERROR, f"{name} events are missing columns: {', '.join(missing)}")]
    if df.empty:
        return issues

    ids = df["Event ID"].astype("string").str.strip()
    blank_ids = int((ids.isna() | (ids == "")).sum())
    if blank_ids:
        issues.append(Issue(ERROR, f"{blank_ids} {name} event(s) have no Event ID"))
    duplicates = int(ids.dropna()[ids.dropna() != ""].duplicated().sum())
    if duplicates:
        issues.append(Issue(ERROR, f"{duplicates} {name} event ID(s) appear more than once"))

    dates = pd.to_datetime(df["Date and Time"], errors="coerce", utc=True, format="ISO8601")
    bad_dates = int(dates.isna().sum())
    if bad_dates:
        issues.append(Issue(ERROR, f"{bad_dates} {name} event(s) have an unreadable date"))

    titles = df["Event Title"].astype("string").str.strip()
    blank_titles = int((titles.isna() | (titles == "")).sum())
    if blank_titles:
        issues.append(Issue(WARNING, f"{blank_titles} {name} event(s) have no title"))
    return issues


def _rsvp_issues(df_past: pd.DataFrame) -> list[Issue]:
    if df_past.empty or "No. of Attendees" not in df_past.columns:
        return []
    rsvps = pd.to_numeric(df_past["No. of Attendees"], errors="coerce")
    issues: list[Issue] = []
    missing = int(rsvps.isna().sum())
    if missing:
        issues.append(Issue(WARNING, f"{missing} past event(s) have no RSVP count"))
    negative = int((rsvps < 0).sum())
    if negative:
        issues.append(Issue(ERROR, f"{negative} past event(s) have a negative RSVP count"))
    return issues


def check_refresh(
    df_up: pd.DataFrame,
    df_past: pd.DataFrame,
    member_count: Any,
    previous: dict[str, Any] | None = None,
) -> list[Issue]:
    """Return the problems with a fetch; ``previous`` is the saved snapshot, if any."""
    issues = _frame_issues(df_up, "upcoming") + _frame_issues(df_past, "past")
    issues += _rsvp_issues(df_past)

    if df_past.empty:
        issues.append(Issue(ERROR, "Meetup returned no past events"))

    members = int(member_count or 0)
    if members <= 0:
        issues.append(Issue(WARNING, "Meetup reported no member count"))

    if previous:
        previous_past = len(previous.get("df_past", []))
        if previous_past and len(df_past) < previous_past * (1 - MAX_PAST_EVENT_LOSS):
            issues.append(
                Issue(
                    ERROR,
                    f"Past events fell from {previous_past} to {len(df_past)} since the "
                    "last snapshot",
                )
            )
        previous_members = int(previous.get("member_count") or 0)
        if members > 0 and previous_members and members < previous_members * (1 - MAX_MEMBER_DROP):
            issues.append(
                Issue(
                    WARNING,
                    f"Members fell from {previous_members} to {members} since the last snapshot",
                )
            )
    return issues


def has_errors(issues: list[Issue]) -> bool:
    return any(issue.level == ERROR for issue in issues)
