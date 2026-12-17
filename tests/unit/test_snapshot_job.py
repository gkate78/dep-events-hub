"""The daily refresh job reports whether it really refreshed the data."""

import logging

import pandas as pd
import pytest

from meetup_dashboard import snapshot


def dashboard(source):
    return {
        "source": source,
        "saved_at": "2026-12-17T22:00:00+00:00",
        "member_count": 6371,
        "df_past": pd.DataFrame([{"Event ID": "1"}, {"Event ID": "2"}]),
        "df_up": pd.DataFrame(),
    }


def test_live_refresh_succeeds(monkeypatch, caplog):
    monkeypatch.setattr(snapshot, "get_dashboard_data", lambda urlname: dashboard("Live API"))

    with caplog.at_level(logging.INFO, logger="fetch_snapshot"):
        assert snapshot.main() == 0

    assert "members=6371 past=2 upcoming=0" in caplog.text


@pytest.mark.parametrize("source", ["Snapshot fallback", "Unavailable", None])
def test_refresh_without_live_data_fails(monkeypatch, caplog, source):
    monkeypatch.setattr(snapshot, "get_dashboard_data", lambda urlname: dashboard(source))

    assert snapshot.main() == 1
    assert "live Meetup API was unavailable" in caplog.text


def test_refresh_that_raises_fails(monkeypatch, caplog):
    def broken(urlname):
        raise RuntimeError("disk full")

    monkeypatch.setattr(snapshot, "get_dashboard_data", broken)

    assert snapshot.main() == 1
    assert "disk full" in caplog.text
