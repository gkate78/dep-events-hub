"""Pages show the saved Meetup data at once and refresh it in the background."""

import threading

import pandas as pd
import pytest

from dep_events_hub import app as dashboard

DAY = 86400
COLUMNS = [
    "Event ID",
    "Event Title",
    "Date and Time",
    "Event URL",
    "Online?",
    "No. of Attendees",
    "Speakers",
]


def events(count):
    return pd.DataFrame(
        [
            {
                "Event ID": str(i),
                "Event Title": f"Meetup {i}",
                "Date and Time": "2026-01-10T19:00:00+08:00",
                "Event URL": f"https://www.meetup.com/x/events/{i}/",
                "Online?": False,
                "No. of Attendees": 30,
                "Speakers": "",
            }
            for i in range(1, count + 1)
        ],
        columns=COLUMNS,
    )


@pytest.fixture
def meetup(tmp_path, monkeypatch):
    """A fake Meetup API with a temporary snapshot; counts how often it is fetched."""

    class Meetup:
        past = events(12)
        fetches = 0
        error: Exception | None = None

        def load_data(self, urlname):
            self.fetches += 1
            if self.error:
                raise self.error
            return events(0), self.past

        def save(self, count, age_seconds):
            """Write a snapshot of ``count`` past events, saved ``age_seconds`` ago."""
            saved_at = pd.Timestamp.now(tz="UTC") - pd.Timedelta(seconds=age_seconds)
            dashboard._save_snapshot_to_sqlite(
                dashboard.SNAPSHOT_PATH,
                {
                    "saved_at": saved_at.isoformat(),
                    "member_count": 100,
                    "upcoming": [],
                    "past": events(count).to_dict(orient="records"),
                },
            )
            dashboard._saved_dashboard.clear()

    fake = Meetup()
    monkeypatch.setattr(dashboard, "SNAPSHOT_PATH", str(tmp_path / "meetup_snapshot.db"))
    monkeypatch.setattr(dashboard, "SNAPSHOT_BACKEND", "file")
    monkeypatch.setattr(dashboard, "SPEAKER_OVERRIDES_PATH", str(tmp_path / "overrides.db"))
    monkeypatch.setattr(dashboard, "DATA_TTL_SECONDS", DAY)
    monkeypatch.setattr(dashboard, "_refresh_state", dashboard._RefreshState())
    monkeypatch.setattr(dashboard, "load_data", fake.load_data)
    monkeypatch.setattr(
        dashboard,
        "gql_request",
        lambda query, variables: {
            "data": {"groupByUrlname": {"stats": {"memberCounts": {"all": 120}}}}
        },
    )
    dashboard._saved_dashboard.clear()
    dashboard.get_dashboard_data.clear()
    yield fake
    finish_refresh()
    dashboard._saved_dashboard.clear()
    dashboard.get_dashboard_data.clear()


def finish_refresh():
    for thread in threading.enumerate():
        if thread.name == "meetup-refresh":
            thread.join(timeout=10)
            assert not thread.is_alive()


def test_a_page_does_not_wait_for_meetup(meetup, monkeypatch):
    meetup.save(10, age_seconds=3600)
    answer = threading.Event()
    fetch = meetup.load_data

    def slow_load_data(urlname):
        assert answer.wait(timeout=10)
        return fetch(urlname)

    monkeypatch.setattr(dashboard, "load_data", slow_load_data)

    first = dashboard.load_dashboard_data("group")  # Meetup has not answered yet
    second = dashboard.load_dashboard_data("group")

    assert len(first["df_past"]) == len(second["df_past"]) == 10
    assert first["source"] == dashboard.SAVED_SOURCE
    answer.set()
    finish_refresh()
    assert len(dashboard.load_dashboard_data("group")["df_past"]) == 12
    assert meetup.fetches == 1  # shared by both visits


def test_nothing_saved_yet_waits_for_meetup(meetup):
    data = dashboard.load_dashboard_data("group")

    assert data["source"] == "Live API"
    assert len(data["df_past"]) == 12


def test_meetup_is_asked_again_only_when_the_saved_data_is_old(meetup, monkeypatch):
    clock = {"now": 1000.0}
    monkeypatch.setattr(dashboard.time_module, "monotonic", lambda: clock["now"])

    assert dashboard.start_background_refresh("group", saved(3600)) is not None
    finish_refresh()
    clock["now"] += DAY

    assert dashboard.start_background_refresh("group", saved(DAY - 60)) is None
    assert dashboard.start_background_refresh("group", saved(DAY + 60)) is not None


def test_data_saved_minutes_ago_is_not_fetched_again(meetup):
    assert dashboard.start_background_refresh("group", saved(60)) is None


def saved(age_seconds):
    return (pd.Timestamp.now(tz="UTC") - pd.Timedelta(seconds=age_seconds)).isoformat()


def test_a_failed_refresh_keeps_the_saved_data_and_waits_before_retrying(meetup, monkeypatch):
    clock = {"now": 1000.0}
    monkeypatch.setattr(dashboard.time_module, "monotonic", lambda: clock["now"])
    meetup.save(10, age_seconds=2 * DAY)
    meetup.error = RuntimeError("Meetup is down")

    dashboard.load_dashboard_data("group")
    finish_refresh()
    data = dashboard.load_dashboard_data("group")
    finish_refresh()

    assert len(data["df_past"]) == 10
    assert data["source"] == "Snapshot fallback"  # old and not refreshing: pages warn
    assert meetup.fetches == 1

    meetup.error = None
    clock["now"] += dashboard.REFRESH_RETRY_SECONDS
    dashboard.load_dashboard_data("group")
    finish_refresh()
    data = dashboard.load_dashboard_data("group")

    assert meetup.fetches == 2
    assert len(data["df_past"]) == 12
    assert data["source"] == dashboard.SAVED_SOURCE


def test_a_failed_refresh_of_recent_data_does_not_alarm_visitors(meetup):
    meetup.save(10, age_seconds=3600)
    meetup.error = RuntimeError("Meetup is down")

    dashboard.load_dashboard_data("group")
    finish_refresh()

    assert dashboard.load_dashboard_data("group")["source"] == dashboard.SAVED_SOURCE


def test_an_incomplete_fetch_never_reaches_the_pages(meetup):
    meetup.save(100, age_seconds=3600)  # Meetup now returns only 12 of them

    dashboard.load_dashboard_data("group")
    finish_refresh()

    assert len(dashboard.load_dashboard_data("group")["df_past"]) == 100
