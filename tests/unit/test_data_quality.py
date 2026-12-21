"""A bad Meetup fetch must not replace the last good snapshot."""

import pandas as pd
import pytest

from meetup_dashboard import app as dashboard
from meetup_dashboard.data_quality import ERROR, WARNING, check_refresh, has_errors

COLUMNS = [
    "Event ID",
    "Event Title",
    "Date and Time",
    "Event URL",
    "Online?",
    "No. of Attendees",
    "Speakers",
]


def events(count, start=1, rsvps=30):
    return pd.DataFrame(
        [
            {
                "Event ID": str(i),
                "Event Title": f"Meetup {i}",
                "Date and Time": f"2026-0{1 + i % 9}-10T19:00:00+08:00",
                "Event URL": f"https://www.meetup.com/x/events/{i}/",
                "Online?": False,
                "No. of Attendees": rsvps,
                "Speakers": "",
            }
            for i in range(start, start + count)
        ],
        columns=COLUMNS,
    )


def messages(issues, level):
    return [issue.message for issue in issues if issue.level == level]


def test_a_clean_fetch_has_no_issues():
    previous = {"df_past": events(100), "member_count": 6300}
    assert check_refresh(events(2, start=500), events(101), 6372, previous) == []


def test_first_fetch_without_a_snapshot_is_checked_on_its_own():
    assert check_refresh(events(0), events(3), 6372, None) == []


def test_no_past_events_is_an_error():
    issues = check_refresh(events(0), events(0), 6372)
    assert messages(issues, ERROR) == ["Meetup returned no past events"]


def test_losing_past_events_since_the_last_snapshot_is_an_error():
    previous = {"df_past": events(114), "member_count": 6372}

    # One deleted event is normal; a page of 100 missing is not.
    assert not has_errors(check_refresh(events(0), events(113), 6372, previous))
    issues = check_refresh(events(0), events(100), 6372, previous)
    assert messages(issues, ERROR) == ["Past events fell from 114 to 100 since the last snapshot"]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda df: df.assign(**{"Event ID": ["1", "", "3"]}), "1 past event(s) have no Event ID"),
        (
            lambda df: df.assign(**{"Event ID": ["1", "1", "3"]}),
            "1 past event ID(s) appear more than once",
        ),
        (
            lambda df: df.assign(**{"Date and Time": ["soon", None, "2026-01-01"]}),
            "2 past event(s) have an unreadable date",
        ),
        (
            lambda df: df.assign(**{"No. of Attendees": [10, -1, 5]}),
            "1 past event(s) have a negative RSVP count",
        ),
        (
            lambda df: df.drop(columns=["Event URL"]),
            "past events are missing columns: Event URL",
        ),
    ],
)
def test_broken_rows_are_errors(change, expected):
    issues = check_refresh(events(0), change(events(3)), 6372)
    assert expected in messages(issues, ERROR)


def test_small_problems_are_warnings_only():
    past = events(3).assign(**{"No. of Attendees": [10, None, 5], "Event Title": ["A", "", "C"]})
    previous = {"df_past": events(3), "member_count": 6372}

    issues = check_refresh(events(0), past, 5000, previous)

    assert not has_errors(issues)
    assert messages(issues, WARNING) == [
        "1 past event(s) have no title",
        "1 past event(s) have no RSVP count",
        "Members fell from 6372 to 5000 since the last snapshot",
    ]


def test_missing_member_count_is_a_warning():
    assert messages(check_refresh(events(0), events(3), 0), WARNING) == [
        "Meetup reported no member count"
    ]


@pytest.fixture
def live_fetch(tmp_path, monkeypatch):
    """Point the app at a temporary snapshot and fake the Meetup API."""
    monkeypatch.setattr(dashboard, "SNAPSHOT_PATH", str(tmp_path / "meetup_snapshot.db"))
    monkeypatch.setattr(dashboard, "SNAPSHOT_BACKEND", "file")
    monkeypatch.setattr(dashboard, "SPEAKER_OVERRIDES_PATH", str(tmp_path / "overrides.db"))
    monkeypatch.setattr(
        dashboard,
        "gql_request",
        lambda query, variables: {
            "data": {"groupByUrlname": {"stats": {"memberCounts": {"all": 6372}}}}
        },
    )
    dashboard.get_dashboard_data.clear()

    def fetch(df_past):
        dashboard.get_dashboard_data.clear()
        monkeypatch.setattr(dashboard, "load_data", lambda urlname: (events(0), df_past))
        return dashboard.get_dashboard_data("group")

    return fetch


def test_a_bad_fetch_keeps_the_last_good_snapshot(live_fetch):
    good = live_fetch(events(114))
    assert good["quality_issues"] == []
    assert len(dashboard.load_snapshot()["df_past"]) == 114

    bad = live_fetch(events(20))

    assert has_errors(bad["quality_issues"])
    assert len(dashboard.load_snapshot()["df_past"]) == 114
