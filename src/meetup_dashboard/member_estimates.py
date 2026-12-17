"""Estimated membership history from a Meetup member export.

The app records the member count each day from its first refresh onward
(``member_counts`` in the snapshot database). To show growth before that, the
month-end counts are estimated from the "Joined Group on" dates in Meetup's
member export (Members > Export in the organizer tools).

Only the monthly totals are kept, in ``member_counts_estimated.csv``. The
export itself has names and member IDs and must not be committed. The
estimates count current members only: people who left the group are not in the
export, so earlier months are somewhat low.

Regenerate the totals from a fresh export on your own machine; the README's
"Membership estimates" section has the Docker command. In any Python 3.11
environment with the requirements installed, from the repo folder (the package
is not installed, so ``src`` goes on the path):

    PYTHONPATH=src python -m meetup_dashboard.member_estimates path/to/group_members.csv
"""

from __future__ import annotations

import os
import sys

import pandas as pd

ESTIMATES_PATH = os.path.join(os.path.dirname(__file__), "member_counts_estimated.csv")
JOINED_COLUMN = "Joined Group on"
COLUMNS = ["day", "member_count"]


def estimate_from_export(export: pd.DataFrame) -> pd.DataFrame:
    """Month-end member counts from join dates, for every complete month.

    The month of the latest join is treated as incomplete and left out; the
    daily recording covers it.
    """
    joined = pd.to_datetime(export[JOINED_COLUMN], format="%B %d, %Y", errors="coerce").dropna()
    if joined.empty:
        return pd.DataFrame(columns=COLUMNS)
    joins = joined.dt.to_period("M").value_counts().sort_index()
    months = pd.period_range(joins.index.min(), joins.index.max(), freq="M")
    totals = joins.reindex(months, fill_value=0).cumsum()
    totals = totals[totals.index < joined.max().to_period("M")]
    return pd.DataFrame(
        {
            "day": totals.index.to_timestamp(how="end").normalize(),
            "member_count": totals.astype(int).to_numpy(),
        }
    )


def load_estimates(path: str | None = None) -> pd.DataFrame:
    path = ESTIMATES_PATH if path is None else path
    if not os.path.exists(path):
        return pd.DataFrame(columns=COLUMNS)
    estimates = pd.read_csv(path)
    estimates["day"] = pd.to_datetime(estimates["day"])
    return estimates[COLUMNS]


def with_estimates(history: pd.DataFrame | None, estimates: pd.DataFrame) -> pd.DataFrame:
    """Recorded history preceded by the estimates for earlier days.

    Recorded counts always win: estimates are only used before the first
    recorded day. Adds an ``estimated`` column.
    """
    recorded = (
        history.copy()
        if history is not None and not history.empty
        else pd.DataFrame(columns=COLUMNS)
    )
    recorded["estimated"] = False
    earlier = estimates.copy()
    if not recorded.empty:
        earlier = earlier[earlier["day"] < pd.to_datetime(recorded["day"]).min()]
    earlier["estimated"] = True
    parts = [part for part in (earlier, recorded) if not part.empty]
    if not parts:
        return pd.DataFrame(columns=[*COLUMNS, "estimated"])
    combined = pd.concat(parts, ignore_index=True)
    combined["day"] = pd.to_datetime(combined["day"])
    combined["estimated"] = combined["estimated"].astype(bool)
    return combined.sort_values("day").reset_index(drop=True)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(
            "Usage: PYTHONPATH=src python -m meetup_dashboard.member_estimates "
            "GROUP_MEMBERS_EXPORT.csv"
        )
        return 2
    estimates = estimate_from_export(pd.read_csv(args[0]))
    out = estimates.assign(day=estimates["day"].dt.strftime("%Y-%m-%d"))
    out.to_csv(ESTIMATES_PATH, index=False)
    print(f"Wrote {len(out)} months to {ESTIMATES_PATH}")
    if not out.empty:
        print(out.tail(3).to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
