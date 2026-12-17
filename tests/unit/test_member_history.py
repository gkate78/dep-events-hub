import sqlite3

import pandas as pd

from meetup_dashboard import app as dashboard
from meetup_dashboard.insights import member_growth_takeaway, monthly_members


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


def daily(*rows):
    days, counts = zip(*rows, strict=True)
    return pd.DataFrame({"day": pd.to_datetime(list(days)), "member_count": list(counts)})


def test_monthly_members_keeps_each_months_last_count():
    history = daily(
        ("2026-10-03", 6250),
        ("2026-10-31", 6290),
        ("2026-11-15", 6320),
        ("2026-11-30", 6346),
        ("2026-12-01", 6346),
        ("2026-12-16", 6371),
    )

    monthly = monthly_members(history)

    assert monthly["month"].dt.strftime("%Y-%m").tolist() == ["2026-10", "2026-11", "2026-12"]
    assert monthly["member_count"].tolist() == [6290, 6346, 6371]
    assert monthly["change"].tolist()[1:] == [56, 25]
    assert pd.isna(monthly["change"].iloc[0])


def test_member_growth_takeaway_reads_by_month():
    history = daily(("2026-10-31", 6290), ("2026-11-30", 6346), ("2026-12-16", 6371))

    assert member_growth_takeaway(history) == (
        "6,371 members in December 2026, up 25 from November 2026. " "Up 81 since October 2026."
    )
    assert member_growth_takeaway(history.tail(2)) == (
        "6,371 members in December 2026, up 25 from November 2026."
    )
    assert member_growth_takeaway(history.tail(1)) == (
        "6,371 members in December 2026, the first month recorded. "
        "Monthly growth appears from next month."
    )
    assert member_growth_takeaway(daily(("2026-11-30", 6346), ("2026-12-16", 6340))) == (
        "6,340 members in December 2026, down 6 from November 2026."
    )
    assert member_growth_takeaway(daily(("2026-11-30", 6346), ("2026-12-16", 6346))) == (
        "6,346 members in December 2026, no change from November 2026."
    )
    assert member_growth_takeaway(history.iloc[0:0]) == "No member counts recorded yet."
    assert monthly_members(history.iloc[0:0]).empty
