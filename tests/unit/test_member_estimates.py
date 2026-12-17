import pandas as pd

from meetup_dashboard import member_estimates as est
from meetup_dashboard.insights import monthly_members


def export(*joined):
    # Only the join date matters; real exports also carry names and IDs.
    return pd.DataFrame({"Joined Group on": list(joined), "Name": ["x"] * len(joined)})


def test_estimates_count_members_at_each_complete_month_end():
    estimates = est.estimate_from_export(
        export(
            "September 14, 2023",
            "October 4, 2023",
            "October 4, 2023",
            "December 7, 2023",
            "February 1, 2024",
        )
    )

    assert estimates["day"].dt.strftime("%Y-%m-%d").tolist() == [
        "2023-09-30",
        "2023-10-31",
        "2023-11-30",
        "2023-12-31",
        "2024-01-31",
    ]
    # November has no joins but still carries the running total; February,
    # the month of the latest join, is incomplete and left out.
    assert estimates["member_count"].tolist() == [1, 3, 3, 4, 4]


def test_estimates_keep_only_dates_and_counts():
    estimates = est.estimate_from_export(export("May 1, 2025", "June 2, 2025"))

    assert list(estimates.columns) == ["day", "member_count"]


def test_estimates_from_an_export_without_join_dates_are_empty():
    assert est.estimate_from_export(export("", "not a date")).empty


def history(*rows):
    days, counts = zip(*rows, strict=True)
    return pd.DataFrame({"day": pd.to_datetime(list(days)), "member_count": list(counts)})


def test_recorded_counts_win_over_estimates():
    estimates = history(("2026-10-31", 6180), ("2026-11-30", 6337), ("2026-12-31", 9999))
    recorded = history(("2026-12-16", 6371), ("2026-12-17", 6371))

    combined = est.with_estimates(recorded, estimates)

    assert combined["day"].dt.strftime("%Y-%m-%d").tolist() == [
        "2026-10-31",
        "2026-11-30",
        "2026-12-16",
        "2026-12-17",
    ]
    assert combined["estimated"].tolist() == [True, True, False, False]
    monthly = monthly_members(combined)
    assert monthly["member_count"].tolist() == [6180, 6337, 6371]
    assert monthly["estimated"].tolist() == [True, True, False]
    assert monthly["change"].tolist()[1:] == [157, 34]


def test_estimates_alone_and_neither():
    estimates = history(("2026-10-31", 6180))

    assert est.with_estimates(None, estimates)["estimated"].tolist() == [True]
    assert est.with_estimates(history(("2026-12-16", 6371)), history(("2026-10-31", 1)).iloc[0:0])[
        "estimated"
    ].tolist() == [False]
    assert est.with_estimates(None, estimates.iloc[0:0]).empty


def test_load_estimates_reads_the_totals_file(tmp_path):
    path = tmp_path / "estimates.csv"
    path.write_text("day,member_count\n2026-11-30,6337\n", encoding="utf-8")

    loaded = est.load_estimates(str(path))

    assert loaded["member_count"].tolist() == [6337]
    assert est.load_estimates(str(tmp_path / "missing.csv")).empty


def test_main_writes_totals_from_an_export(tmp_path, monkeypatch):
    out = tmp_path / "estimates.csv"
    source = tmp_path / "export.csv"
    export("May 1, 2025", "June 2, 2025", "July 3, 2025").to_csv(source, index=False)
    monkeypatch.setattr(est, "ESTIMATES_PATH", str(out))

    assert est.main([str(source)]) == 0
    assert out.read_text(encoding="utf-8").splitlines() == [
        "day,member_count",
        "2025-05-31,1",
        "2025-06-30,2",
    ]
    assert est.main([]) == 2


def test_committed_estimates_are_monthly_totals_only():
    committed = est.load_estimates()

    assert list(committed.columns) == ["day", "member_count"]
    assert committed["day"].is_monotonic_increasing
    assert committed["member_count"].is_monotonic_increasing
    assert (committed["day"].dt.is_month_end).all()
