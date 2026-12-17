import pandas as pd
import pytest

from meetup_dashboard import insights as ins
from meetup_dashboard.metrics import speaker_appearances

NOW = "2026-12-16T12:00:00+08:00"


def _events(rows):
    return pd.DataFrame(
        [
            {
                "Event ID": str(i),
                "Event Title": title,
                "Date and Time": when,
                "No. of Attendees": attendees,
                "Speakers": speakers,
            }
            for i, (title, when, attendees, speakers) in enumerate(rows)
        ]
    )


PAST = _events(
    [
        ("A | DataMasters Episode 1", "2025-02-01T19:00:00+08:00", 40, "Ana Cruz"),
        ("B | DataMasters Episode 2", "2025-04-01T19:00:00+08:00", 44, ""),
        ("C | DataMasters Episode 3", "2025-06-01T19:00:00+08:00", 42, ""),
        ("D | DataMasters Episode 4", "2026-02-01T19:00:00+08:00", 20, "Ana Cruz"),
        ("E | DataMasters Episode 5", "2026-05-01T19:00:00+08:00", 22, "Ben Reyes"),
        ("F | DataMasters Episode 6", "2026-09-01T19:00:00+08:00", 21, ""),
        ("AI Study Group: RAG", "2025-03-01T19:00:00+08:00", 35, "Cara Lim"),
        ("PyData Global", "2026-11-20T19:00:00+08:00", 150, ""),
    ]
)


@pytest.fixture
def events():
    return ins.prepare_events(PAST)


@pytest.fixture
def window():
    return ins.make_window(12, NOW)


def test_compare_periods_splits_into_equal_windows(events, window):
    periods = ins.compare_periods(events, window)

    assert periods["recent"]["events"] == 4
    assert periods["prior"]["events"] == 4
    assert periods["recent"]["median_attendance"] == 21.5
    assert periods["prior"]["median_attendance"] == 41.0
    assert periods["recent"]["total_attendance"] == 213


def test_series_scorecard_statuses(events, window):
    card = ins.series_scorecard(events, window).set_index("Series")

    assert card.loc["DataMasters", "Status"] == "Slowing"
    assert card.loc["DataMasters", "Change"] == pytest.approx(-0.5)
    assert card.loc["AI Study Group", "Status"] == "Dormant"
    assert card.loc["Talks & Workshops", "Status"] == "New"
    assert list(card.index) == ["DataMasters", "AI Study Group", "Talks & Workshops"]


def test_series_status_needs_enough_events_to_call_a_trend(window):
    recent = window.now - pd.Timedelta(days=10)
    assert ins.series_status(2, 5, -0.6, recent, window) == "Too few events"
    assert ins.series_status(3, 3, 0.10, recent, window) == "Steady"
    assert ins.series_status(3, 3, 0.20, recent, window) == "Growing"


def test_takeaways_read_as_sentences(events, window):
    periods = ins.compare_periods(events, window)
    card = ins.series_scorecard(events, window)

    assert ins.trend_takeaway(periods, window) == (
        "4 events in the last 12 months, against 4 in the 12 months before. "
        "The median event had 21.5 RSVPs, down 48% from 41."
    )
    assert ins.series_takeaway(card) == (
        "DataMasters RSVPs are down 50% (median 21, was 42). "
        "No AI Study Group sessions in the last 6 months."
    )


def test_weekday_comparison_is_within_series():
    # Small hangouts on Tuesdays should not make Tuesday look weak.
    tuesdays = pd.date_range("2026-01-06 19:00", periods=10, freq="W-TUE", tz="Asia/Manila")
    saturdays = pd.date_range("2026-01-03 14:00", periods=10, freq="W-SAT", tz="Asia/Manila")
    rows = [("Beginner Tambayan Tuesdays", day.isoformat(), 10, "") for day in tuesdays]
    rows += [(f"Talk {i}", day.isoformat(), 60, "") for i, day in enumerate(saturdays)]
    events = ins.prepare_events(_events(rows))

    by_weekday = ins.relative_attendance_by_weekday(events).set_index("weekday")

    assert by_weekday["relative"].round(2).to_dict() == pytest.approx(
        {name: 1.0 for name in by_weekday.index}
    )
    assert ins.weekday_takeaway(by_weekday.reset_index()).endswith("no weekday stands out.")


def test_speaker_pipeline_and_invite_back(window):
    appearances = speaker_appearances(PAST)

    pipeline = ins.speaker_pipeline(appearances).set_index("year")
    assert pipeline.loc[2025].to_dict() == {"first_time": 2, "returning": 0}
    assert pipeline.loc[2026].to_dict() == {"first_time": 1, "returning": 1}

    invite = ins.invite_back(appearances, window)
    assert invite["Speaker"].tolist() == ["Cara Lim"]
    assert ins.speaker_coverage(PAST) == (4, 8)


def test_ratings_by_series(events):
    feedback = pd.DataFrame({"event_id": ["0", "0", "3", "99"], "rating": [5, 4, 3, 1]})

    ratings = ins.ratings_by_series(events, feedback).set_index("Series")

    assert ratings.loc["DataMasters"].to_dict() == {
        "Average rating": 4.0,
        "Ratings": 3,
        "Events rated": 2,
        "Events held": 6,
    }
    assert ins.ratings_by_series(events, pd.DataFrame()).empty


# --- Home page highlights ---

HOME_PAST = _events(
    [
        ("A | DataMasters Episode 1", "2026-01-10T19:00:00+08:00", 20, "Ana Cruz"),
        ("B | DataMasters Episode 2", "2026-02-10T19:00:00+08:00", 22, ""),
        ("C | DataMasters Episode 3", "2026-03-10T19:00:00+08:00", 24, ""),
        ("D | DataMasters Episode 4", "2026-07-10T19:00:00+08:00", 30, "Ana Cruz"),
        ("E | DataMasters Episode 5", "2026-09-10T19:00:00+08:00", 34, "Ben Reyes"),
        ("F | DataMasters Episode 6", "2026-11-10T19:00:00+08:00", 36, "Dan Uy & Eva Sy"),
        ("AI Study Group: RAG", "2024-03-01T19:00:00+08:00", 300, "Cara Lim"),
    ]
)


def _highlights(df):
    window = ins.make_window(ins.HOME_WINDOW_MONTHS, now=NOW)
    return ins.home_highlights(ins.prepare_events(df), speaker_appearances(df), window)


def test_home_highlights_cover_only_the_last_six_months():
    trend, crowd, series, speakers = _highlights(HOME_PAST)

    assert (trend.label, trend.value) == ("RSVPs per event", "34 median")
    assert trend.detail == ("3 events in the last 6 months, up 55% from 22 in the 6 months before.")
    # The all-time biggest event (300 RSVPs, 2024) is too old to show.
    assert crowd.event["Event Title"] == "F | DataMasters Episode 6"
    assert crowd.detail == "36 RSVPs on Nov 10, 2026 · DataMasters"
    assert (series.value, series.detail) == (
        "DataMasters",
        "Median RSVPs up 55%, from 22 to 34.",
    )
    # Ana spoke before the window, so only Ben, Dan and Eva are new.
    assert speakers.value == "3"
    assert speakers.detail == "First talks in the last 6 months: Dan Uy, Eva Sy, Ben Reyes."


def test_home_highlights_say_when_the_window_is_empty():
    old = HOME_PAST[HOME_PAST["Event Title"].str.contains("Episode 1|RAG")]

    trend, crowd, series, speakers = _highlights(old)

    assert trend.value == "No events"
    assert crowd.event is None and crowd.detail == "No RSVP figures for the last 6 months."
    assert series.value == "Quiet"
    assert speakers.value == "0"


def test_a_new_series_is_called_out_when_none_is_growing():
    df = _events(
        [
            ("A | DataMasters Episode 1", "2026-02-10T19:00:00+08:00", 30, ""),
            ("B | DataMasters Episode 2", "2026-09-10T19:00:00+08:00", 30, ""),
            ("AI Study Group: Agents", "2026-10-01T19:00:00+08:00", 25, ""),
        ]
    )

    series = _highlights(df)[2]

    assert (series.value, series.detail) == (
        "AI Study Group",
        "New in the last 6 months: 1 event so far.",
    )


def test_a_series_returning_after_a_break_is_not_called_new():
    df = _events(
        [
            ("Open Track Kickoff", "2025-03-10T19:00:00+08:00", 40, ""),
            ("DEP Open Track Demo Day", "2026-10-01T19:00:00+08:00", 50, ""),
        ]
    )

    series = _highlights(df)[2]

    assert (series.value, series.detail) == (
        "Open Track",
        "Back after a break: 1 event in the last 6 months, none in the 6 months before.",
    )


# --- Recent rankings ---


def test_recent_speakers_ignore_talks_before_the_window(window):
    df = _events(
        [
            ("Old 1", "2024-01-10T19:00:00+08:00", 200, "Old Hand"),
            ("Old 2", "2024-02-10T19:00:00+08:00", 200, "Old Hand"),
            ("Old 3", "2024-03-10T19:00:00+08:00", 200, "Old Hand"),
            ("New 1", "2026-03-10T19:00:00+08:00", 30, "Ana Cruz"),
            ("New 2", "2026-09-10T19:00:00+08:00", 50, "Ana Cruz & Ben Reyes"),
            ("New 3", "2026-11-10T19:00:00+08:00", 60, "Cara Lim"),
        ]
    )

    board = ins.recent_speakers(speaker_appearances(df), window)

    assert board.to_dict("records") == [
        {"Speaker": "Ana Cruz", "Talks": 2, "Avg RSVPs": 40, "Last talk": "Sep 10, 2026"},
        {"Speaker": "Cara Lim", "Talks": 1, "Avg RSVPs": 60, "Last talk": "Nov 10, 2026"},
        {"Speaker": "Ben Reyes", "Talks": 1, "Avg RSVPs": 50, "Last talk": "Sep 10, 2026"},
    ]


def _weekly(day, start, periods, title):
    days = pd.date_range(start, periods=periods, freq=f"W-{day}", tz="Asia/Manila")
    return [(f"{title} {i}", d.isoformat(), 40, "") for i, d in enumerate(days)]


def test_weekday_chart_covers_the_compared_period(window):
    # Ten old Mondays and ten recent Saturdays: only Saturdays are in the last 24 months.
    rows = _weekly("MON", "2022-01-03 19:00", 10, "Old talk")
    rows += _weekly("SAT", "2026-06-06 14:00", 10, "Talk")

    by_weekday, period = ins.weekday_events(ins.prepare_events(_events(rows)), window)

    assert period == "the last 24 months"
    assert by_weekday["weekday"].tolist() == ["Saturday"]


def test_weekday_chart_falls_back_to_all_time_when_recent_events_are_few(window):
    rows = _weekly("MON", "2022-01-03 19:00", 10, "Old talk")
    rows += _weekly("SAT", "2026-06-06 14:00", 3, "Talk")

    by_weekday, period = ins.weekday_events(ins.prepare_events(_events(rows)), window)

    assert period == "all time"
    assert by_weekday["weekday"].tolist() == ["Monday"]
