import pandas as pd
import pytest

from meetup_dashboard.app import ALL_SERIES, filter_events_by_series, series_overview
from meetup_dashboard.series import BY_SLUG, SERIES, series_for_title


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        # Real titles from the DEP Meetup group.
        ("Importance of Data Visualization | DataMasters Episode 22", "DataMasters"),
        ("Data Masters Meetup 04-26-2025", "DataMasters"),
        ("Career Checkpoint / Kumustahan Session | DataMasters 2026 Episode 2", "DataMasters"),
        ("🎙️ DEP AI Study Group - Deep Dive into RAG & Vector Databases!", "AI Study Group"),
        ("DEP AI Study Session: What is Agentic AI and Why It Matters", "AI Study Group"),
        ("DEP Open Track Demo Day: Cohort 1 Builders Show What They Shipped", "Open Track"),
        (
            "Databricks End-to-End Crash Course | DEB Learning Session # 3",
            "DEB Learning Sessions",
        ),
        ("DEP Data Presenters Online Ep1 S2 2024", "Data Presenters Online"),
        ("July 2026 Quick Kumustahan session ", "Kumustahan & Tambayan"),
        ("Beginner Tambayan Tuesdays", "Kumustahan & Tambayan"),
        ("KWENTUHAN MEETUP", "Kumustahan & Tambayan"),
        ("Data Engineering Pilipinas Meet-Up Year 3", "Community Meetups"),
        ("DEP SOUTH MEETUP YEAR 2", "Community Meetups"),
        ("PyData Global 2026", "Talks & Workshops"),
        ("", "Talks & Workshops"),
        (None, "Talks & Workshops"),
    ],
)
def test_series_for_title(title, expected):
    assert series_for_title(title).name == expected


def test_series_slugs_are_unique_and_url_safe():
    assert len(BY_SLUG) == len(SERIES)
    assert all(slug.replace("-", "").isalnum() and slug.islower() for slug in BY_SLUG)


def _events(*rows):
    return pd.DataFrame(
        [
            {"Event ID": event_id, "Event Title": title, "Date and Time": when, "Event URL": ""}
            for event_id, title, when in rows
        ]
    )


def test_filter_events_by_series():
    events = _events(
        ("1", "Ep 1 | DataMasters 2026 Episode 1", "2026-02-07T10:00:00+08:00"),
        ("2", "PyData Global 2026", "2026-12-09T10:00:00+08:00"),
    )

    assert filter_events_by_series(events, "DataMasters")["Event ID"].tolist() == ["1"]
    assert filter_events_by_series(events, ALL_SERIES)["Event ID"].tolist() == ["1", "2"]
    assert filter_events_by_series(events, "Open Track").empty


def test_series_overview_counts_and_picks_next_and_latest():
    past = _events(
        ("1", "Old | DataMasters Episode 1", "2025-01-10T10:00:00+08:00"),
        ("2", "Newer | DataMasters Episode 2", "2026-03-10T10:00:00+08:00"),
        ("3", "PyData Global 2026", "2026-12-09T10:00:00+08:00"),
    )
    upcoming = _events(
        ("9", "Later | DataMasters Episode 4", "2027-03-01T10:00:00+08:00"),
        ("8", "Sooner | DataMasters Episode 3", "2027-01-15T10:00:00+08:00"),
    )

    overview = {item["series"].name: item for item in series_overview(upcoming, past)}

    assert list(overview) == ["DataMasters", "Talks & Workshops"]
    datamasters = overview["DataMasters"]
    assert (datamasters["total"], datamasters["upcoming"]) == (4, 2)
    assert datamasters["next"]["Event ID"] == "8"
    assert datamasters["latest"]["Event ID"] == "2"
    assert overview["Talks & Workshops"]["next"] is None
    assert series_overview(pd.DataFrame(), pd.DataFrame()) == []


def test_deb_series_spells_out_data_engineering_bulacan():
    from meetup_dashboard.series import BY_SLUG

    assert "Data Engineering Bulacan" in BY_SLUG["deb-learning-sessions"].blurb
