"""Helpers for running dashboard pages offline with Streamlit's AppTest."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from streamlit.testing.v1 import AppTest

ROOT_DIR = Path(__file__).resolve().parents[2]
MANILA_OFFSET = "+08:00"


def meetup_datetime(moment: datetime) -> str:
    """Format a time the way the Meetup API reports DEP events."""
    local = moment.astimezone(UTC) + timedelta(hours=8)
    return local.strftime("%Y-%m-%dT%H:%M:%S") + MANILA_OFFSET


def event(event_id: str, title: str, when: datetime, **extra: Any) -> dict[str, Any]:
    row = {
        "Event ID": event_id,
        "Event Title": title,
        "Date and Time": meetup_datetime(when),
        "Event URL": f"https://www.meetup.com/data-engineering-pilipinas/events/{event_id}/",
        "Online?": True,
        "Speakers": "Ana Cruz",
    }
    row.update(extra)
    return row


def run_page(page: str, query_params: dict[str, str] | None = None) -> AppTest:
    """Run a page script (``meetup.py`` or ``pages/...``) once and return it."""
    at = AppTest.from_file(str(ROOT_DIR / page), default_timeout=60)
    at.query_params["vw"] = "1200"
    for key, value in (query_params or {}).items():
        at.query_params[key] = value
    at.run()
    assert not at.exception, [item.value for item in at.exception]
    return at


def page_text(at: AppTest) -> str:
    """All markdown, caption and alert text the run rendered, joined."""
    parts = [element.value for element in at.markdown]
    for kind in (at.caption, at.info, at.success, at.warning, at.error):
        parts.extend(element.value for element in kind)
    return "\n".join(str(part) for part in parts)
