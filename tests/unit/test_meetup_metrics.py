import pandas as pd

from meetup_dashboard.app import format_event_mode, format_yes_no, speaker_events
from meetup_dashboard.metrics import (
    build_sparkline,
    build_speaker_leaderboard,
    compute_pulse,
    safe_metric,
    speaker_identity_key,
    split_speaker_names,
)


def test_speaker_identity_key_removes_honorifics_credentials_and_accents():
    assert speaker_identity_key("Dr. María Santos, PhD") == "maria santos"


def test_speaker_leaderboard_uses_reviewed_aliases_but_does_not_guess_spellings():
    df = pd.DataFrame(
        [
            {
                "Event Title": "A",
                "Date and Time": "2025-01-01",
                "No. of Attendees": 60,
                "Speakers": "Maria Santos",
            },
            {
                "Event Title": "B",
                "Date and Time": "2025-02-01",
                "No. of Attendees": 40,
                "Speakers": "M. Santos",
            },
            {
                "Event Title": "C",
                "Date and Time": "2025-03-01",
                "No. of Attendees": 80,
                "Speakers": "Maria Santes",
            },
        ]
    )
    aliases = {
        "maria santos": ("spk_014", "Maria Santos"),
        "m santos": ("spk_014", "Maria Santos"),
    }

    board = build_speaker_leaderboard(df, aliases)

    assert board.loc[board["Speaker"] == "Maria Santos", "Sessions"].iloc[0] == 2
    assert "Maria Santes" in board["Speaker"].tolist()


def test_speaker_leaderboard_uses_raw_speaker_text_when_available():
    df = pd.DataFrame(
        [
            {
                "Event Title": "A",
                "Date and Time": "2025-01-01",
                "No. of Attendees": 60,
                "Speakers": "Maria Santos",
                "Speakers Raw": "Dr. María Santos, PhD",
            }
        ]
    )

    board = build_speaker_leaderboard(df, {"maria santos": ("spk_014", "Maria Santos")})

    assert board["Speaker"].tolist() == ["Maria Santos"]


def test_speaker_events_returns_all_events_for_selected_speaker():
    df = pd.DataFrame(
        [
            {"Event Title": "Online", "Speakers": "Maria Santos", "Online?": True},
            {"Event Title": "In person", "Speakers": "Maria Santos", "Online?": False},
            {"Event Title": "Other", "Speakers": "Another Speaker", "Online?": True},
        ]
    )

    events = speaker_events(df, "Maria Santos")

    assert events["Event Title"].tolist() == ["Online", "In person"]


def test_safe_metric_mean_handles_nan():
    series = pd.Series([10, None, 20, 30])
    assert safe_metric(series, "mean") == 20


def test_build_sparkline_returns_na_with_insufficient_data():
    assert build_sparkline([None, 5]) == "n/a"


def test_build_speaker_leaderboard_sorts_by_sessions_then_attendance():
    df = pd.DataFrame(
        [
            {
                "Event Title": "A",
                "Date and Time": "2025-01-01",
                "No. of Attendees": 60,
                "Speakers": "Ana, Ben",
            },
            {
                "Event Title": "B",
                "Date and Time": "2025-02-01",
                "No. of Attendees": 40,
                "Speakers": "Ana",
            },
            {
                "Event Title": "C",
                "Date and Time": "2025-03-01",
                "No. of Attendees": 80,
                "Speakers": "Ben",
            },
        ]
    )
    board = build_speaker_leaderboard(df)
    assert board.iloc[0]["Speaker"] == "Ben"
    assert int(board.iloc[0]["Sessions"]) == 2


def test_build_speaker_leaderboard_excludes_missing_and_nan_speakers():
    df = pd.DataFrame(
        [
            {
                "Event Title": "A",
                "Date and Time": "2025-01-01",
                "No. of Attendees": 60,
                "Speakers": "Ana",
            },
            {
                "Event Title": "B",
                "Date and Time": "2025-02-01",
                "No. of Attendees": 40,
                "Speakers": "nan",
            },
            {
                "Event Title": "C",
                "Date and Time": "2025-03-01",
                "No. of Attendees": 80,
                "Speakers": None,
            },
            {
                "Event Title": "D",
                "Date and Time": "2025-04-01",
                "No. of Attendees": 50,
                "Speakers": "-",
            },
            {
                "Event Title": "E",
                "Date and Time": "2025-05-01",
                "No. of Attendees": 55,
                "Speakers": "",
            },
        ]
    )
    board = build_speaker_leaderboard(df)
    assert board["Speaker"].tolist() == ["Ana"]


def test_split_speaker_names_handles_joiners_and_credentials():
    assert split_speaker_names("Jessie Dimanlig and Jake Robert Mongaya") == [
        "Jessie Dimanlig",
        "Jake Robert Mongaya",
    ]
    assert split_speaker_names("Nina Comia & Ian James Maceres") == [
        "Nina Comia",
        "Ian James Maceres",
    ]
    assert split_speaker_names("Engr. Bob Mathew D. Sunga, MSDS") == [
        "Engr. Bob Mathew D. Sunga, MSDS"
    ]


def test_build_speaker_leaderboard_splits_joiners_without_counting_credentials():
    df = pd.DataFrame(
        [
            {
                "Event Title": "A",
                "Date and Time": "2025-01-01",
                "No. of Attendees": 60,
                "Speakers": "Jessie Dimanlig and Jake Robert Mongaya",
            },
            {
                "Event Title": "B",
                "Date and Time": "2025-02-01",
                "No. of Attendees": 40,
                "Speakers": "Engr. Bob Mathew D. Sunga, MSDS",
            },
            {
                "Event Title": "C",
                "Date and Time": "2025-03-01",
                "No. of Attendees": 80,
                "Speakers": "jessie dimanlig",
            },
        ]
    )

    board = build_speaker_leaderboard(df)

    assert "MSDS" not in board["Speaker"].tolist()
    assert "Jake Robert Mongaya" in board["Speaker"].tolist()
    assert board.loc[board["Speaker"] == "Jessie Dimanlig", "Sessions"].iloc[0] == 2


def test_compute_pulse_structure_and_bounds():
    df_up = pd.DataFrame([{"Event Title": "up-1"}, {"Event Title": "up-2"}])
    df_past = pd.DataFrame(
        [
            {"Date and Time": "2025-01-01", "No. of Attendees": 20},
            {"Date and Time": "2025-02-01", "No. of Attendees": 40},
            {"Date and Time": "2025-03-01", "No. of Attendees": 60},
            {"Date and Time": "2025-04-01", "No. of Attendees": 50},
            {"Date and Time": "2025-05-01", "No. of Attendees": 80},
            {"Date and Time": "2025-06-01", "No. of Attendees": 100},
        ]
    )
    pulse = compute_pulse(1000, df_up, df_past)
    assert set(pulse.keys()) == {
        "score",
        "label",
        "community",
        "activity",
        "attendance",
        "momentum",
        "sparkline",
    }
    assert 0 <= pulse["score"] <= 100


def test_format_yes_no_handles_bools_and_snapshot_strings():
    series = pd.Series([True, False, "True", "false", None])
    assert series.apply(format_yes_no).tolist()[:4] == ["Yes", "No", "Yes", "No"]
    assert format_yes_no(None) is None


def test_format_yes_no_reads_dataframe_booleans():
    # Under NumPy 2 a DataFrame cell's boolean type is named "bool", so a
    # type-name check for "bool_" left these values unformatted.
    frame = pd.DataFrame({"Online?": [True, False]})
    assert [format_yes_no(value) for value in frame["Online?"]] == ["Yes", "No"]


def test_format_event_mode_reads_dataframe_booleans():
    # A row taken from a DataFrame holds NumPy booleans, which never satisfy
    # ``is True``; that check labelled every next event "TBA".
    row = pd.DataFrame([{"Online?": True}, {"Online?": False}])
    assert format_event_mode(row.iloc[0]["Online?"]) == "Online"
    assert format_event_mode(row.iloc[1]["Online?"]) == "In-person"


def test_format_event_mode_handles_snapshot_strings_and_missing_values():
    assert format_event_mode("True") == "Online"
    assert format_event_mode(" false ") == "In-person"
    assert format_event_mode(None) == "TBA"
    assert format_event_mode(float("nan")) == "TBA"
    assert format_event_mode("maybe") == "TBA"


def test_build_speaker_leaderboard_can_list_the_latest_talk_first():
    df = pd.DataFrame(
        [
            {
                "Event Title": "A",
                "Date and Time": "2024-01-01",
                "No. of Attendees": 90,
                "Speakers": "Old Hand",
            },
            {
                "Event Title": "B",
                "Date and Time": "2024-02-01",
                "No. of Attendees": 90,
                "Speakers": "Old Hand",
            },
            {
                "Event Title": "C",
                "Date and Time": "2026-11-01",
                "No. of Attendees": 20,
                "Speakers": "New Voice",
            },
        ]
    )

    assert build_speaker_leaderboard(df)["Speaker"].tolist() == ["Old Hand", "New Voice"]
    latest = build_speaker_leaderboard(df, latest_first=True)
    assert latest["Speaker"].tolist() == ["New Voice", "Old Hand"]
