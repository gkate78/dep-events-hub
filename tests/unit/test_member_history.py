import sqlite3

import pandas as pd

from meetup_dashboard import app as dashboard
from meetup_dashboard.insights import member_growth_takeaway


def test_one_row_per_manila_day_and_later_refresh_wins(tmp_path):
    path = str(tmp_path / "meetup_snapshot.db")

    dashboard.record_member_count(path, 6300, "2026-12-14T02:00:00+00:00")
    dashboard.record_member_count(path, 6310, "2026-12-14T10:00:00+00:00")  # same day
    # 17:00 UTC on Dec 14 is already Dec 15 in Manila.
    dashboard.record_member_count(path, 6325, "2026-12-14T17:00:00+00:00")
    dashboard.record_member_count(path, 6371, "2026-12-16T01:00:00")  # naive means UTC

    history = dashboard.load_member_history(path)

    assert history["day"].dt.strftime("%Y-%m-%d").tolist() == [
        "2026-12-14",
        "2026-12-15",
        "2026-12-16",
    ]
    assert history["member_count"].tolist() == [6310, 6325, 6371]


def test_save_snapshot_records_the_count_and_keeps_history(tmp_path, monkeypatch):
    path = str(tmp_path / "meetup_snapshot.db")
    monkeypatch.setattr(dashboard, "SNAPSHOT_PATH", path)
    monkeypatch.setattr(dashboard, "SNAPSHOT_BACKEND", "file")
    with sqlite3.connect(path) as conn:
        dashboard._ensure_snapshot_sqlite_schema(path)
        conn.execute(
            "INSERT INTO member_counts VALUES ('2026-01-01', 5000, '2026-01-01T00:00:00Z')"
        )

    dashboard.save_snapshot(pd.DataFrame(), pd.DataFrame(), 6371)
    dashboard.save_snapshot(pd.DataFrame(), pd.DataFrame(), 0)  # Meetup gave no count

    history = dashboard.load_member_history(path)
    assert history["member_count"].tolist() == [5000, 6371]
    # The snapshot itself still keeps only the latest payload.
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM snapshot").fetchone() == (1,)


def test_member_history_is_empty_without_a_sqlite_snapshot(tmp_path):
    assert dashboard.load_member_history(str(tmp_path / "missing.db")).empty
    assert dashboard.load_member_history(str(tmp_path / "snapshot.json")).empty


def test_member_growth_takeaway():
    history = pd.DataFrame(
        {"day": pd.to_datetime(["2026-12-01", "2026-12-16"]), "member_count": [6346, 6371]}
    )
    assert member_growth_takeaway(history) == (
        "6,371 members on Dec 16, 2026, up 25 since Dec 01, 2026."
    )
    assert member_growth_takeaway(history.tail(1)).startswith(
        "6,371 members on Dec 16, 2026, the first day recorded."
    )
    assert member_growth_takeaway(history.iloc[0:0]) == "No member counts recorded yet."
