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
