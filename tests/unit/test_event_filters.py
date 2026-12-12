import pandas as pd

from meetup_dashboard.app import MONTH_FILTER_OPTIONS, event_years, filter_events_by_period

EVENTS = pd.DataFrame(
    {
        "Event ID": ["1", "2", "3", "4"],
        "Date and Time": [
            "2025-03-05T19:00:00+08:00",
            "2026-03-12T19:00:00+08:00",
            "2026-07-01T19:00:00+08:00",
            "not a date",
        ],
    }
)


def test_event_years_lists_parseable_years_oldest_first():
    assert event_years(EVENTS) == [2025, 2026]
    assert event_years(pd.DataFrame()) == []
    assert event_years(None) == []


def test_filter_events_by_period_by_year_and_month():
    assert filter_events_by_period(EVENTS, 2026)["Event ID"].tolist() == ["2", "3"]
    assert filter_events_by_period(EVENTS, 2026, "March")["Event ID"].tolist() == ["2"]
    assert filter_events_by_period(EVENTS, 2026, "December").empty


def test_filter_events_by_period_without_a_year_returns_no_rows():
    filtered = filter_events_by_period(EVENTS, None)
    assert filtered.empty
    assert list(filtered.columns) == list(EVENTS.columns)


def test_month_filter_options_map_names_to_month_numbers():
    assert MONTH_FILTER_OPTIONS[0] == "All"
    assert MONTH_FILTER_OPTIONS.index("January") == 1
    assert MONTH_FILTER_OPTIONS.index("December") == 12
