"""Offline storage and network isolation for page tests.

Pages run in this process under Streamlit's AppTest, so the fixture can point
runtime storage at a temporary directory and make the Meetup API unreachable.
The dashboard then serves the snapshot written by the returned function.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import requests
import streamlit as st

from dep_events_hub import app as dashboard
from dep_events_hub import member_estimates

ROOT_DIR = Path(__file__).resolve().parents[2]


@pytest.fixture
def offline_dashboard(tmp_path, monkeypatch):
    """Isolate storage under ``tmp_path`` and block the Meetup API.

    Returns a function that writes the snapshot the dashboard shows.
    """

    def unreachable(*args, **kwargs):
        raise requests.exceptions.ConnectionError("Meetup API disabled in tests")

    # `streamlit run` puts the entry script's directory on sys.path, which the
    # pages rely on for `import streamlit_app`; AppTest does not.
    monkeypatch.syspath_prepend(str(ROOT_DIR))
    monkeypatch.setattr(dashboard.requests, "post", unreachable)
    monkeypatch.setattr(dashboard, "MAX_RETRIES", 1)
    # A refresh thread could outlive its test and reach the real API.
    monkeypatch.setattr(dashboard, "start_background_refresh", lambda urlname, saved_at: None)
    for setting, filename in {
        "SNAPSHOT_PATH": "meetup_snapshot.db",
        "FEEDBACK_DATA_PATH": "feedback.db",
        "EVENT_BOOKINGS_PATH": "event_bookings.db",
        "SPEAKER_OVERRIDES_PATH": "speaker_overrides.db",
    }.items():
        monkeypatch.setattr(dashboard, setting, str(tmp_path / filename))
    # Pages start without membership estimates; tests that need them write their own.
    monkeypatch.setattr(member_estimates, "ESTIMATES_PATH", str(tmp_path / "estimates.csv"))
    st.cache_data.clear()

    def write_snapshot(upcoming: list[dict[str, Any]], past: list[dict[str, Any]]) -> None:
        dashboard._save_snapshot_to_sqlite(
            dashboard.SNAPSHOT_PATH,
            {
                "saved_at": datetime.now(UTC).isoformat(),
                "member_count": 100,
                "upcoming": upcoming,
                "past": past,
            },
        )

    yield write_snapshot
    st.cache_data.clear()
