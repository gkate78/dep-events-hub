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


def test_filter_events_by_period_can_keep_every_year():
    from meetup_dashboard.app import ALL_YEARS

    assert filter_events_by_period(EVENTS, ALL_YEARS)["Event ID"].tolist() == ["1", "2", "3"]
    assert filter_events_by_period(EVENTS, ALL_YEARS, "March")["Event ID"].tolist() == ["1", "2"]


def test_event_links_show_pipes_and_brackets_as_written():
    # Regression: Markdown escapes inside the HTML link showed as "\|" on the page.
    from meetup_dashboard.app import format_event_link

    link = format_event_link("🚀 Data Viz | DataMasters [Ep 22] <b>", "https://www.meetup.com/x/")
    assert ">Data Viz | DataMasters [Ep 22] &lt;b&gt;</a>" in link
    assert format_event_link("Title", "javascript:alert(1)").startswith('<a href="#"')


def test_calendar_month_options_cover_the_archive_and_a_year_ahead():
    from datetime import date

    from meetup_dashboard.app import _format_calendar_month, calendar_month_options

    options = calendar_month_options(["2025-11-08T10:00:00+08:00"], date(2026, 12, 17))

    assert options[0] == "2025-11"
    assert options[-1] == "2027-12"
    assert "2026-12" in options
    assert len(options) == 26
    assert _format_calendar_month("2026-12") == "December 2026"


def test_calendar_month_options_without_events_start_this_month():
    from datetime import date

    from meetup_dashboard.app import calendar_month_options

    options = calendar_month_options([], date(2026, 12, 17))

    assert options[0] == "2026-12"
    assert len(options) == 13


def test_compact_columns_skips_missing_columns():
    from meetup_dashboard.app import compact_columns

    df = pd.DataFrame({"Event Title": ["A"], "Date and Time": ["x"], "Feedback": ["f"]})

    result = compact_columns(df, ["Event Title", "Date and Time", "No. of Attendees", "Feedback"])

    assert list(result.columns) == ["Event Title", "Date and Time", "Feedback"]
